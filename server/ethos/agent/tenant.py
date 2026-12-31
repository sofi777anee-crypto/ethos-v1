"""Multi-tenant session isolation, API key authentication, and rate limiting."""

from collections import deque
from dataclasses import replace
import hashlib
import hmac
from pathlib import Path
import shutil
import threading
import time
from typing import Any, Deque, Dict, Iterable, Optional, Set, Tuple

from .accounts import AccountManager
from .backends import LocalLinuxBackend, ProotConversationBackend, create_execution_backend
from .core import GeneralAIAgent
from .conversation_migration import migrate_workspace
from .profiles import ProfileManager


class SlidingWindowRateLimiter:
    """Thread-safe per-tenant sliding-window rate limiter (requests per minute)."""

    def __init__(self, max_requests_per_minute: int = 60) -> None:
        self.max_requests = max(0, max_requests_per_minute)
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, tenant_id: str) -> Tuple[bool, int]:
        """Returns (allowed, retry_after_seconds)."""
        if self.max_requests <= 0:
            return True, 0
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            q = self._hits.setdefault(tenant_id, deque())
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                retry_after = max(1, int(60.0 - (now - q[0])) + 1)
                return False, retry_after
            q.append(now)
            return True, 0


class TenantManager:
    """Manages isolated GeneralAIAgent instances, workspaces, and locks per tenant/session."""

    def __init__(
        self,
        default_agent: GeneralAIAgent,
        api_keys: Optional[Iterable[str]] = None,
        account_manager: Optional[AccountManager] = None,
    ) -> None:
        self.default_agent = default_agent
        self.api_keys: Set[str] = {k.strip() for k in (api_keys or []) if k and k.strip()}
        self.account_manager = account_manager or AccountManager(default_agent.config.data_dir / "accounts.db")
        self._root_dir = default_agent.config.workspace_dir.parent
        self._profile_manager = ProfileManager(self._root_dir)
        self._agents: Dict[str, GeneralAIAgent] = {"default": default_agent}
        self._locks: Dict[str, threading.Lock] = {"default": threading.Lock()}
        self._conversation_agents: Dict[Tuple[str, str], GeneralAIAgent] = {}
        self._conversation_locks: Dict[Tuple[str, str], threading.Lock] = {}
        self._registry_lock = threading.Lock()

    def authenticate(self, auth_header: str, api_key_header: str) -> Tuple[bool, str]:
        """Validates static or DB-issued API keys. Returns (ok, matched_identity)."""
        token = ""
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
        elif api_key_header.strip():
            token = api_key_header.strip()

        if token:
            for valid in self.api_keys:
                if hmac.compare_digest(token, valid):
                    return True, valid
            acct = self.account_manager.verify_api_key(token)
            if acct is not None:
                return True, f"user:{acct['user_id']}"
            return False, ""

        if not self.api_keys and not self.account_manager.auth_required():
            return True, ""
        return False, ""

    @staticmethod
    def _sanitize_tenant_id(raw: str) -> str:
        cleaned = "".join(c for c in raw.strip() if c.isalnum() or c in ("-", "_"))
        return cleaned[:48] or "default"

    def resolve_tenant_id(self, explicit_id: str = "", matched_key: str = "") -> str:
        if matched_key.startswith("user:"):
            uid = matched_key.split(":", 1)[1]
            if explicit_id and explicit_id.strip():
                return self._sanitize_tenant_id(f"{uid}_{explicit_id}")
            return self._sanitize_tenant_id(f"user_{uid}")
        if explicit_id and explicit_id.strip():
            return self._sanitize_tenant_id(explicit_id)
        if matched_key:
            digest = hashlib.sha256(matched_key.encode("utf-8")).hexdigest()[:12]
            return f"key_{digest}"
        return "default"

    def get_agent_and_lock(self, tenant_id: str) -> Tuple[GeneralAIAgent, threading.Lock]:
        tid = self._sanitize_tenant_id(tenant_id)
        with self._registry_lock:
            if tid not in self._agents:
                paths = self._profile_manager.get_profile_paths(f"tenant_{tid}")
                cfg = replace(
                    self.default_agent.config,
                    workspace_dir=paths["workspace_dir"],
                    data_dir=paths["data_dir"],
                )
                backend = create_execution_backend(
                    getattr(self.default_agent.execution_backend, "name", "local"),
                    cfg.workspace_dir,
                    require_sandbox=cfg.require_sandbox,
                )
                self._agents[tid] = GeneralAIAgent(
                    config=cfg,
                    llm=self.default_agent.llm,
                    fallback_llm=self.default_agent.fallback_llm,
                    execution_backend=backend,
                    policy=self.default_agent.policy,
                    model_router=self.default_agent.model_router,
                )
                self._locks[tid] = threading.Lock()
            return self._agents[tid], self._locks[tid]

    def find_public_session(self, token: str) -> Optional[Dict[str, Any]]:
        """Resolve a public share token across all tenants to a read-only snapshot."""
        with self._registry_lock:
            agents = list(self._agents.values())
        for agent in agents:
            try:
                found = agent.session_store.find_public_session(token)
            except Exception:
                found = None
            if not found:
                continue
            sid = str(found.get("session_id") or "")
            rows = agent.session_store.get_session_messages(sid)
            messages = [
                {
                    "role": str(row.get("role") or ""),
                    "content": str(row.get("content") or ""),
                    "timestamp": str(row.get("timestamp") or ""),
                }
                for row in rows
                if row.get("role") in ("user", "assistant")
            ]
            return {
                "session_id": sid,
                "title": str(found.get("title") or "Shared conversation"),
                "created_at": str(found.get("created_at") or ""),
                "messages": messages,
            }
        return None

    def tenant_usage_summary(self, tenant_id: str) -> Dict[str, float]:
        """Aggregate telemetry cost/tokens/calls across all agents of one tenant."""
        tid = self._sanitize_tenant_id(tenant_id)
        with self._registry_lock:
            agents = []
            base = self._agents.get(tid)
            if base is not None:
                agents.append(base)
            agents.extend(
                agent for (t, _sid), agent in self._conversation_agents.items() if t == tid
            )
        summary: Dict[str, float] = {
            "estimated_cost_usd": 0.0,
            "total_tokens": 0,
            "llm_calls": 0,
        }
        for agent in agents:
            try:
                data = agent.telemetry.summary()
            except Exception:
                continue
            summary["estimated_cost_usd"] += float(data.get("estimated_cost_usd", 0.0) or 0.0)
            summary["total_tokens"] += int(data.get("total_tokens", 0) or 0)
            summary["llm_calls"] += int(data.get("llm_calls", 0) or 0)
        summary["estimated_cost_usd"] = round(summary["estimated_cost_usd"], 6)
        return summary

    def get_conversation_agent(
        self, tenant_id: str, session_id: str, create_isolated: bool = False
    ) -> Tuple[GeneralAIAgent, threading.Lock]:
        """Return an agent whose workspace and non-transcript data belong to one conversation."""
        tid = self._sanitize_tenant_id(tenant_id)
        sid = self._sanitize_tenant_id(session_id)
        if not session_id or sid != session_id:
            raise ValueError("Invalid conversation id")
        account_agent, account_lock = self.get_agent_and_lock(tid)
        meta = account_agent.session_store.get_session_meta(sid)
        if not meta.get("created_at"):
            raise KeyError("Conversation not found")
        has_messages = bool(account_agent.session_store.get_session_messages(sid))
        key = (tid, sid)
        with account_lock, self._registry_lock:
            if key not in self._conversation_agents:
                base = account_agent.config
                conv_root = base.data_dir.parent / "conversations" / sid
                conv_data = conv_root / "data"
                conv_workspace = conv_root / "workspace"
                conv_root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                conv_root.mkdir(mode=0o700, exist_ok=True)
                conv_workspace.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                if not conv_workspace.is_dir():
                    if has_messages and not create_isolated and base.workspace_dir.is_dir():
                        # Existing sessions used the account workspace. Take a one-time
                        # snapshot so their files remain available while future writes
                        # and reads belong only to this conversation.
                        migrate_workspace(base.workspace_dir, base.data_dir, conv_root, sid)
                    else:
                        conv_workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
                workspace_dir = conv_workspace
                cfg = replace(
                    base,
                    workspace_dir=workspace_dir,
                    data_dir=conv_data,
                    profile_data_dir=base.profile_dir,
                    session_db_path=base.sessions_db_path,
                    conversation_isolated=True,
                )
                backend_name = getattr(account_agent.execution_backend, "name", "local")
                if backend_name == "local":
                    if shutil.which("proot-distro") and shutil.which("proot"):
                        backend = ProotConversationBackend(cfg.workspace_dir, tid, sid)
                    else:
                        backend = LocalLinuxBackend(
                            cfg.workspace_dir,
                            resource_limited=True,
                            max_file_bytes=1024 * 1024 * 1024,
                        )
                else:
                    backend = create_execution_backend(
                        backend_name,
                        cfg.workspace_dir,
                        require_sandbox=cfg.require_sandbox,
                    )
                agent = GeneralAIAgent(
                    config=cfg,
                    llm=account_agent.llm,
                    fallback_llm=account_agent.fallback_llm,
                    execution_backend=backend,
                    policy=account_agent.policy,
                    model_router=account_agent.model_router,
                    session_store=account_agent.session_store,
                    initial_session_id=sid,
                )
                from .memory import Message
                for row in account_agent.session_store.get_session_messages(sid):
                    agent.conversation.add(Message(
                        role=row["role"], content=row["content"], timestamp=row["timestamp"]
                    ))
                self._conversation_agents[key] = agent
                self._conversation_locks[key] = threading.Lock()
            return self._conversation_agents[key], self._conversation_locks[key]

    def discard_conversation_agent(self, tenant_id: str, session_id: str) -> None:
        """Close and remove one deleted conversation's private runtime data."""
        tid = self._sanitize_tenant_id(tenant_id)
        sid = self._sanitize_tenant_id(session_id)
        key = (tid, sid)
        with self._registry_lock:
            agent = self._conversation_agents.pop(key, None)
            self._conversation_locks.pop(key, None)
        if agent is not None:
            agent.shutdown()
            remove_environment = getattr(agent.execution_backend, "remove_environment", None)
            if remove_environment is not None:
                try:
                    remove_environment()
                except Exception:
                    # Keep filesystem/account deletion independent from runtime cleanup.
                    pass
        account_agent, _ = self.get_agent_and_lock(tid)
        conv_root = account_agent.config.data_dir.parent / "conversations" / sid
        if conv_root.is_dir():
            shutil.rmtree(conv_root)

    def find_agent_by_app_slug(
        self, slug: str, tenant_id: Optional[str] = None
    ) -> Tuple[GeneralAIAgent, threading.Lock]:
        with self._registry_lock:
            if tenant_id is None:
                agents = [(tid, ag, self._locks[tid]) for tid, ag in self._agents.items()]
                agents.extend((f"{tid}_{sid}", ag, self._conversation_locks[(tid, sid)])
                              for (tid, sid), ag in self._conversation_agents.items())
            else:
                tid = self._sanitize_tenant_id(tenant_id)
                base_agent = self._agents.get(tid)
                agents = [(tid, base_agent, self._locks[tid])] if base_agent is not None else []
                agents.extend((f"{tid}_{sid}", ag, self._conversation_locks[(tid, sid)])
                              for (agent_tid, sid), ag in self._conversation_agents.items()
                              if agent_tid == tid)
            for _, ag, lock in agents:
                try:
                    if ag.webapp_host.get_app(slug) is not None:
                        return ag, lock
                except Exception:
                    pass
            if tenant_id is None or self._sanitize_tenant_id(tenant_id) == "default":
                return self._agents["default"], self._locks["default"]
            return self._agents[self._sanitize_tenant_id(tenant_id)], self._locks[self._sanitize_tenant_id(tenant_id)]

    def find_agent_by_game_slug(
        self, slug: str, tenant_id: Optional[str] = None
    ) -> Tuple[GeneralAIAgent, threading.Lock]:
        with self._registry_lock:
            if tenant_id is None:
                agents = [(tid, ag, self._locks[tid]) for tid, ag in self._agents.items()]
                agents.extend((f"{tid}_{sid}", ag, self._conversation_locks[(tid, sid)])
                              for (tid, sid), ag in self._conversation_agents.items())
            else:
                tid = self._sanitize_tenant_id(tenant_id)
                base_agent = self._agents.get(tid)
                agents = [(tid, base_agent, self._locks[tid])] if base_agent is not None else []
                agents.extend((f"{tid}_{sid}", ag, self._conversation_locks[(tid, sid)])
                              for (agent_tid, sid), ag in self._conversation_agents.items()
                              if agent_tid == tid)
            for _, ag, lock in agents:
                try:
                    if ag.game_sandbox.get_game(slug) is not None:
                        return ag, lock
                except Exception:
                    pass
            if tenant_id is None or self._sanitize_tenant_id(tenant_id) == "default":
                return self._agents["default"], self._locks["default"]
            return self._agents[self._sanitize_tenant_id(tenant_id)], self._locks[self._sanitize_tenant_id(tenant_id)]

    def shutdown_all(self) -> None:
        with self._registry_lock:
            for ag in [*self._agents.values(), *self._conversation_agents.values()]:
                ag.shutdown()
