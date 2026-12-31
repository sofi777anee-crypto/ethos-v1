"""Per-Tenant Isolated Cloud Sandbox Orchestrator: E2B Primary -> Docker -> Local (00.31.0 v)."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional
import urllib.request

from .backends import build_safe_env, is_blocked_command


class CloudSandboxManager:
    """Manages isolated per-tenant sandboxes with E2B MicroVMs as primary and Docker/Local fallback."""

    def __init__(
        self,
        data_dir: Path,
        image: str = "python:3.11-slim-bookworm",
        network: str = "",
        memory_limit: str = "512m",
        cpus: str = "1.0",
        pids_limit: int = 128,
        ttl_seconds: int = 1800,
        e2b_api_key: Optional[str] = None,
        e2b_template: Optional[str] = None,
        runner_fn: Optional[Callable[[List[str], int], Dict[str, Any]]] = None,
        e2b_handler: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
    ) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.data_dir / "cloud_sandboxes.json"
        self.image = (image or os.getenv("ETHOS_SANDBOX_IMAGE") or "python:3.11-slim-bookworm").strip()
        net = (network or os.getenv("AGENT_DOCKER_NETWORK") or "none").strip().lower()
        self.network = net if net in ("none", "bridge") else "none"
        self.memory_limit = memory_limit
        self.cpus = cpus
        self.pids_limit = int(pids_limit)
        self.ttl_seconds = max(60, int(ttl_seconds))
        self.e2b_api_key = (e2b_api_key if e2b_api_key is not None else os.getenv("E2B_API_KEY", "")).strip()
        self.e2b_template = (e2b_template or os.getenv("E2B_TEMPLATE") or "base").strip()
        self.preferred_provider = (os.getenv("ETHOS_SANDBOX_PROVIDER") or "e2b").strip().lower()
        self._runner = runner_fn
        self._e2b_handler = e2b_handler
        self._lock = threading.RLock()
        if not self.state_file.exists():
            self._save({})

    def _load(self) -> Dict[str, Dict[str, Any]]:
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save(self, data: Dict[str, Dict[str, Any]]) -> None:
        self.state_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _sanitize_tenant(tenant_id: str) -> str:
        clean = re.sub(r"[^a-zA-Z0-9_-]", "", (tenant_id or "default").strip())
        return (clean[:36] or "default").lower()

    def container_name(self, tenant_id: str) -> str:
        return f"ethos_sbx_{self._sanitize_tenant(tenant_id)}"

    def e2b_enabled(self) -> bool:
        return self.preferred_provider == "e2b" and bool(self.e2b_api_key or self._e2b_handler is not None)

    def docker_available(self) -> bool:
        return self._runner is not None or shutil.which("docker") is not None

    def _e2b_call(self, action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if self._e2b_handler is not None:
            return self._e2b_handler(action, payload)
        try:
            from e2b import Sandbox  # type: ignore
            if action == "create":
                sbx = Sandbox.create(template=self.e2b_template, api_key=self.e2b_api_key, timeout=self.ttl_seconds)
                return {"ok": True, "sandbox_id": str(sbx.sandbox_id)}
            if action == "exec":
                sbx = Sandbox.connect(str(payload["sandbox_id"]), api_key=self.e2b_api_key)
                res = sbx.commands.run(str(payload["command"]), timeout=int(payload.get("timeout", 30)))
                return {
                    "ok": int(getattr(res, "exit_code", 0)) == 0,
                    "returncode": int(getattr(res, "exit_code", 0)),
                    "stdout": str(getattr(res, "stdout", ""))[:10000],
                    "stderr": str(getattr(res, "stderr", ""))[:4000],
                }
            if action == "kill":
                sbx = Sandbox.connect(str(payload["sandbox_id"]), api_key=self.e2b_api_key)
                sbx.kill()
                return {"ok": True}
        except ImportError:
            pass

        # Pure-Python REST fallback against https://api.e2b.dev
        headers = {"X-API-Key": self.e2b_api_key, "Content-Type": "application/json"}
        if action == "create":
            req = urllib.request.Request(
                "https://api.e2b.dev/sandboxes",
                data=json.dumps({"templateID": self.e2b_template, "timeout": self.ttl_seconds}).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return {"ok": True, "sandbox_id": str(data.get("sandboxID") or data.get("sandboxId") or "")}
        if action == "kill":
            sid = str(payload.get("sandbox_id") or "")
            if sid:
                req = urllib.request.Request(f"https://api.e2b.dev/sandboxes/{sid}", headers=headers, method="DELETE")
                with urllib.request.urlopen(req, timeout=15):
                    pass
            return {"ok": True}
        return {"ok": False, "error": "Install 'e2b' SDK (pip install e2b) to run commands via E2B."}

    def build_create_argv(self, tenant_id: str, workspace_dir: Path) -> List[str]:
        ws = Path(workspace_dir).resolve()
        ws.mkdir(parents=True, exist_ok=True)
        cname = self.container_name(tenant_id)
        return [
            "docker",
            "run",
            "-d",
            "--name",
            cname,
            f"--network={self.network}",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=128m",
            f"--memory={self.memory_limit}",
            f"--cpus={self.cpus}",
            f"--pids-limit={self.pids_limit}",
            "-v",
            f"{ws}:/workspace:rw",
            "-w",
            "/workspace",
            self.image,
            "sleep",
            "infinity",
        ]

    def build_exec_argv(self, tenant_id: str, command: str) -> List[str]:
        return [
            "docker",
            "exec",
            "-w",
            "/workspace",
            self.container_name(tenant_id),
            "bash",
            "--noprofile",
            "--norc",
            "-c",
            command,
        ]

    def _run_cmd(self, argv: List[str], timeout: int = 30) -> Dict[str, Any]:
        if self._runner is not None:
            return self._runner(argv, timeout)
        proc = subprocess.run(
            argv,
            env=build_safe_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return {
            "returncode": proc.returncode,
            "stdout": proc.stdout[:10000],
            "stderr": proc.stderr[:4000],
        }

    def provision(self, tenant_id: str, workspace_dir: Path) -> Dict[str, Any]:
        tid = self._sanitize_tenant(tenant_id)
        cname = self.container_name(tid)
        now = time.time()
        with self._lock:
            data = self._load()
            rec = data.get(tid)
            if rec and rec.get("status") == "running":
                rec["last_used_at"] = now
                self._save(data)
                return {"ok": True, **rec}

            sandbox_id = ""
            if self.e2b_enabled():
                mode = "e2b"
                e2b_res = self._e2b_call("create", {"tenant_id": tid, "template": self.e2b_template})
                if not e2b_res.get("ok"):
                    return {"ok": False, "error": e2b_res.get("error") or "Failed to create E2B sandbox."}
                sandbox_id = str(e2b_res.get("sandbox_id") or "")
            elif self.docker_available():
                mode = "docker"
                self._run_cmd(["docker", "rm", "-f", cname], timeout=15)
                res = self._run_cmd(self.build_create_argv(tid, workspace_dir), timeout=30)
                if res.get("returncode", 1) != 0:
                    return {"ok": False, "error": res.get("stderr") or "Failed to start sandbox container."}
            else:
                allow_local = os.getenv("ETHOS_ALLOW_LOCAL_SANDBOX", "").lower() in ("1", "true", "yes")
                if not allow_local:
                    return {
                        "ok": False,
                        "error": (
                            "No isolated sandbox runtime available. Install Docker or configure E2B; "
                            "set ETHOS_ALLOW_LOCAL_SANDBOX=1 to explicitly allow local execution."
                        ),
                    }
                mode = "local_isolated"

            rec = {
                "tenant_id": tid,
                "container_name": cname,
                "sandbox_id": sandbox_id or cname,
                "mode": mode,
                "image": self.e2b_template if mode == "e2b" else self.image,
                "network": self.network,
                "memory_limit": self.memory_limit,
                "cpus": self.cpus,
                "pids_limit": self.pids_limit,
                "workspace_dir": str(Path(workspace_dir).resolve()),
                "status": "running",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "last_used_at": now,
            }
            data[tid] = rec
            self._save(data)
            return {"ok": True, **rec}

    def execute(self, tenant_id: str, workspace_dir: Path, command: str, timeout: int = 30) -> Dict[str, Any]:
        if is_blocked_command(command):
            return {"ok": False, "error": "Blocked potentially destructive Linux command."}
        prov = self.provision(tenant_id, workspace_dir)
        if not prov.get("ok"):
            return prov
        tid = self._sanitize_tenant(tenant_id)
        if prov["mode"] == "e2b":
            res = self._e2b_call("exec", {"sandbox_id": prov["sandbox_id"], "command": command, "timeout": timeout})
        elif prov["mode"] == "docker":
            res = self._run_cmd(self.build_exec_argv(tid, command), timeout=timeout)
        else:
            if os.getenv("ETHOS_ALLOW_LOCAL_SANDBOX", "").lower() not in ("1", "true", "yes"):
                return {"ok": False, "error": "Local sandbox execution is disabled (isolation unavailable)."}
            ws = Path(workspace_dir).resolve()
            ws.mkdir(parents=True, exist_ok=True)
            proc = subprocess.run(
                ["bash", "--noprofile", "--norc", "-c", command],
                cwd=str(ws),
                env=build_safe_env(),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            res = {"returncode": proc.returncode, "stdout": proc.stdout[:10000], "stderr": proc.stderr[:4000]}
        with self._lock:
            data = self._load()
            if tid in data:
                data[tid]["last_used_at"] = time.time()
                self._save(data)
        return {"ok": res.get("returncode", 1) == 0, "mode": prov["mode"], "sandbox_id": prov["sandbox_id"], "container_name": prov["container_name"], **res}

    def reset(self, tenant_id: str, workspace_dir: Path) -> Dict[str, Any]:
        tid = self._sanitize_tenant(tenant_id)
        cname = self.container_name(tid)
        with self._lock:
            data = self._load()
            rec = data.get(tid) or {}
            if rec.get("mode") == "e2b" and self.e2b_enabled():
                self._e2b_call("kill", {"sandbox_id": rec.get("sandbox_id", "")})
            elif self.docker_available():
                self._run_cmd(["docker", "rm", "-f", cname], timeout=15)
            data.pop(tid, None)
            self._save(data)
        return self.provision(tid, workspace_dir)

    def destroy(self, tenant_id: str) -> Dict[str, Any]:
        tid = self._sanitize_tenant(tenant_id)
        cname = self.container_name(tid)
        with self._lock:
            data = self._load()
            rec = data.pop(tid, None)
            if not rec:
                return {"ok": True, "destroyed": False, "tenant_id": tid}
            if rec.get("mode") == "e2b" and self.e2b_enabled():
                self._e2b_call("kill", {"sandbox_id": rec.get("sandbox_id", "")})
            elif rec.get("mode") == "docker" and self.docker_available():
                self._run_cmd(["docker", "rm", "-f", rec.get("container_name") or cname], timeout=15)
            self._save(data)
            return {"ok": True, "destroyed": True, "tenant_id": tid, "mode": rec.get("mode", "")}

    def cleanup_expired(self, now_ts: Optional[float] = None) -> Dict[str, Any]:
        now = now_ts if now_ts is not None else time.time()
        reaped: List[str] = []
        with self._lock:
            data = self._load()
            for tid, rec in list(data.items()):
                last_used = float(rec.get("last_used_at") or 0.0)
                if (now - last_used) >= self.ttl_seconds:
                    if rec.get("mode") == "e2b" and self.e2b_enabled():
                        self._e2b_call("kill", {"sandbox_id": rec.get("sandbox_id", "")})
                    elif rec.get("mode") == "docker" and self.docker_available():
                        self._run_cmd(["docker", "rm", "-f", rec["container_name"]], timeout=15)
                    reaped.append(tid)
                    data.pop(tid, None)
            if reaped:
                self._save(data)
        return {"ok": True, "reaped": reaped, "remaining": len(data)}

    def list_sandboxes(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        now = time.time()
        with self._lock:
            data = self._load()
            items = list(data.values())
            if tenant_id:
                tid = self._sanitize_tenant(tenant_id)
                items = [x for x in items if x.get("tenant_id") == tid]
            out = []
            for x in items:
                rem = max(0, int(self.ttl_seconds - (now - float(x.get("last_used_at") or now))))
                out.append({**x, "ttl_remaining_seconds": rem})
            return out
