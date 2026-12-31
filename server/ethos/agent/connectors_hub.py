"""Connectors & MCP Hub + Zapier Manager (Phase 13 - v00.13.0)."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.request
import uuid



BUILTIN_CONNECTOR_CATALOG = [
    {"id": "zapier", "name": "Zapier Webhooks", "category": "automation", "auth_type": "webhook_url"},
    {"id": "notion", "name": "Notion", "category": "workspace", "auth_type": "bearer_token"},
    {"id": "github", "name": "GitHub", "category": "developer", "auth_type": "bearer_token"},
    {"id": "slack", "name": "Slack", "category": "messaging", "auth_type": "webhook_url"},
    {"id": "linear", "name": "Linear", "category": "project", "auth_type": "api_key"},
    {"id": "airtable", "name": "Airtable", "category": "database", "auth_type": "bearer_token"},
    {"id": "stripe", "name": "Stripe", "category": "payments", "auth_type": "api_key"},
]


@dataclass
class ConnectorEntry:
    connector_id: str
    provider: str
    name: str
    endpoint_url: str = ""
    api_key: str = ""
    enabled: bool = True
    last_triggered: str = ""
    last_status: str = "ready"


@dataclass
class MCPServerEntry:
    server_id: str
    name: str
    transport: str = "stdio"
    command: List[str] = field(default_factory=list)
    url: str = ""
    enabled: bool = True
    discovered_tools: List[str] = field(default_factory=list)


class ConnectorsHub:
    """Unified Connectors Hub (Zapier, Notion, GitHub, etc.) and MCP Server Registry."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir.resolve()
        self.connectors_file = (self.data_dir / "connectors_hub.json").resolve()
        self.mcp_file = (self.data_dir / "mcp_servers.json").resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        for fp in (self.connectors_file, self.mcp_file):
            if not fp.exists():
                fp.write_text("[]", encoding="utf-8")

    @staticmethod
    def _mask_secret(val: str) -> str:
        s = (val or "").strip()
        if not s:
            return ""
        if len(s) <= 8:
            return "***"
        return s[:4] + "..." + s[-4:]

    def _load_connectors(self) -> List[ConnectorEntry]:
        raw = json.loads(self.connectors_file.read_text(encoding="utf-8"))
        return [ConnectorEntry(**x) for x in raw]

    def _save_connectors(self, items: List[ConnectorEntry]) -> None:
        self.connectors_file.write_text(
            json.dumps([asdict(x) for x in items], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _load_mcp(self) -> List[MCPServerEntry]:
        raw = json.loads(self.mcp_file.read_text(encoding="utf-8"))
        return [MCPServerEntry(**x) for x in raw]

    def _save_mcp(self, items: List[MCPServerEntry]) -> None:
        self.mcp_file.write_text(
            json.dumps([asdict(x) for x in items], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def register_connector(
        self,
        provider: str,
        name: str = "",
        endpoint_url: str = "",
        api_key: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            items = self._load_connectors()
            entry = ConnectorEntry(
                connector_id=uuid.uuid4().hex[:8],
                provider=(provider or "custom").strip().lower(),
                name=(name or provider or "Connector").strip(),
                endpoint_url=(endpoint_url or "").strip(),
                api_key=(api_key or "").strip(),
            )
            items.append(entry)
            self._save_connectors(items)
            out = asdict(entry)
            out["api_key"] = self._mask_secret(out["api_key"])
            return out

    def set_connector_enabled(self, connector_id: str, enabled: bool) -> Dict[str, Any]:
        with self._lock:
            items = self._load_connectors()
            target = next((c for c in items if c.connector_id == connector_id), None)
            if not target:
                raise ValueError(f"Connector '{connector_id}' not found.")
            target.enabled = bool(enabled)
            self._save_connectors(items)
            out = asdict(target)
            out["api_key"] = self._mask_secret(out["api_key"])
            return out

    def list_connectors(self) -> Dict[str, Any]:
        with self._lock:
            masked = []
            for c in self._load_connectors():
                d = asdict(c)
                d["api_key"] = self._mask_secret(d["api_key"])
                masked.append(d)
            return {"catalog": BUILTIN_CONNECTOR_CATALOG, "configured": masked}

    def delete_connector(self, connector_id: str) -> bool:
        with self._lock:
            items = self._load_connectors()
            filtered = [c for c in items if c.connector_id != connector_id]
            if len(filtered) == len(items):
                return False
            self._save_connectors(filtered)
            return True

    def trigger_zapier(self, connector_id: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with self._lock:
            items = self._load_connectors()
            target = next((c for c in items if c.connector_id == connector_id), None)
            if not target:
                raise ValueError(f"Connector '{connector_id}' not found.")
            if not target.endpoint_url:
                raise ValueError(f"Connector '{connector_id}' has no webhook endpoint_url.")
            if not target.endpoint_url.startswith(("http://", "https://")):
                raise ValueError("Webhook endpoint_url must start with http:// or https://")
            low_url = target.endpoint_url.lower()
            if "169.254.169.254" in low_url or "metadata.google.internal" in low_url:
                raise ValueError("Blocked metadata SSRF endpoint_url.")

            body_bytes = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                target.endpoint_url,
                data=body_bytes,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            now = datetime.now(timezone.utc).isoformat()
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    resp_text = resp.read().decode("utf-8", errors="replace")[:400]
                    target.last_triggered = now
                    target.last_status = f"http_{resp.status}"
                    self._save_connectors(items)
                    return {"ok": True, "connector_id": connector_id, "status_code": resp.status, "response": resp_text}
            except urllib.error.URLError as exc:
                target.last_triggered = now
                target.last_status = "error"
                self._save_connectors(items)
                return {"ok": False, "connector_id": connector_id, "error": str(exc.reason)}

    def register_mcp_server(
        self,
        name: str,
        transport: str = "stdio",
        command: Optional[List[str]] = None,
        url: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            items = self._load_mcp()
            srv = MCPServerEntry(
                server_id=uuid.uuid4().hex[:8],
                name=(name or "MCP Server").strip(),
                transport=(transport or "stdio").strip().lower(),
                command=list(command or []),
                url=(url or "").strip(),
            )
            items.append(srv)
            self._save_mcp(items)
            return asdict(srv)

    def list_mcp_servers(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(s) for s in self._load_mcp()]

    def delete_mcp_server(self, server_id: str) -> bool:
        with self._lock:
            items = self._load_mcp()
            filtered = [s for s in items if s.server_id != server_id]
            if len(filtered) == len(items):
                return False
            self._save_mcp(filtered)
            return True

    def discover_mcp_tools(self, server_id: str) -> Dict[str, Any]:
        with self._lock:
            items = self._load_mcp()
            srv = next((s for s in items if s.server_id == server_id), None)
            if not srv:
                raise ValueError(f"MCP server '{server_id}' not found.")
            if srv.transport == "stdio" and srv.command:
                from .mcp import MCPStdioClient
                client = MCPStdioClient(srv.command)
                try:
                    client.start()
                    tools = client.list_tools()
                    names = [str(t.get("name", "")) for t in tools if t.get("name")]
                    srv.discovered_tools = names
                    self._save_mcp(items)
                    return {"server_id": server_id, "tools": names}
                finally:
                    client.close()
            return {"server_id": server_id, "tools": srv.discovered_tools}
