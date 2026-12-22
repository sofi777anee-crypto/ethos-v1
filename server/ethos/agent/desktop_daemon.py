"""My Computer Desktop Daemon Bridge (Phase 11 - v00.11.0): paired desktop nodes, command queue & telemetry."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import threading
import os
from pathlib import Path
import platform
import shutil
from typing import Any, Dict, List, Optional
import uuid


@dataclass
class DesktopNode:
    node_id: str
    hostname: str
    os_name: str
    label: str = "My Computer"
    status: str = "online"
    cpu_load: float = 0.0
    ram_free_mb: int = 0
    disk_free_gb: float = 0.0
    capabilities: List[str] = field(default_factory=lambda: ["sysinfo", "shell", "files"])
    last_seen: str = ""


class DesktopDaemonBridge:
    """Manages paired My Computer desktop daemons (Rust/Python) and their command/result queues."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir.resolve()
        self.nodes_file = (self.data_dir / "desktop_nodes.json").resolve()
        self.cmds_file = (self.data_dir / "desktop_commands.json").resolve()
        self.tokens_file = (self.data_dir / "desktop_pairing_tokens.json").resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        for fp, default in ((self.nodes_file, "[]"), (self.cmds_file, "[]"), (self.tokens_file, "{}")):
            if not fp.exists():
                fp.write_text(default, encoding="utf-8")

    def _load_nodes(self) -> List[DesktopNode]:
        raw = json.loads(self.nodes_file.read_text(encoding="utf-8"))
        return [DesktopNode(**x) for x in raw]

    def _save_nodes(self, nodes: List[DesktopNode]) -> None:
        self.nodes_file.write_text(
            json.dumps([asdict(n) for n in nodes], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _load_cmds(self) -> List[Dict[str, Any]]:
        return json.loads(self.cmds_file.read_text(encoding="utf-8"))

    def _save_cmds(self, cmds: List[Dict[str, Any]]) -> None:
        self.cmds_file.write_text(json.dumps(cmds, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def get_local_telemetry() -> Dict[str, Any]:
        load_1m = 0.0
        try:
            load_1m = round(os.getloadavg()[0], 2)
        except Exception:
            pass
        disk_gb = 0.0
        try:
            disk_gb = round(shutil.disk_usage("/").free / (1024 ** 3), 2)
        except Exception:
            pass
        ram_mb = 0
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        ram_mb = int(line.split()[1]) // 1024
                        break
        except Exception:
            pass
        return {
            "hostname": platform.node() or "local-pc",
            "os_name": f"{platform.system()} {platform.release()}".strip(),
            "cpu_load": load_1m,
            "ram_free_mb": ram_mb,
            "disk_free_gb": disk_gb,
        }

    def create_pairing_token(self, label: str = "My Computer") -> Dict[str, Any]:
        with self._lock:
            token = f"ethos_pair_{uuid.uuid4().hex[:12]}"
            tokens = json.loads(self.tokens_file.read_text(encoding="utf-8"))
            tokens[token] = {
                "label": (label or "My Computer").strip(),
                "created_at": datetime.now(timezone.utc).isoformat(),
                "used": False,
            }
            self.tokens_file.write_text(json.dumps(tokens, ensure_ascii=False, indent=2), encoding="utf-8")
            return {
                "pairing_token": token,
                "label": tokens[token]["label"],
                "rust_daemon_cmd": f"ETHOS_PAIR_TOKEN={token} cargo run --release --manifest-path desktop_daemon_rust/Cargo.toml",
            }

    def register_node(
        self,
        node_id: str = "",
        hostname: str = "",
        os_name: str = "",
        label: str = "My Computer",
        cpu_load: float = 0.0,
        ram_free_mb: int = 0,
        disk_free_gb: float = 0.0,
        capabilities: Optional[List[str]] = None,
        pairing_token: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            with self._lock:
                if pairing_token:
                    tokens = json.loads(self.tokens_file.read_text(encoding="utf-8"))
                    if pairing_token in tokens:
                        label = tokens[pairing_token].get("label", label)
                        tokens[pairing_token]["used"] = True
                        self.tokens_file.write_text(json.dumps(tokens, ensure_ascii=False, indent=2), encoding="utf-8")

                nid = (node_id or uuid.uuid4().hex[:10]).strip()
                now = datetime.now(timezone.utc).isoformat()
                nodes = self._load_nodes()
                existing = next((n for n in nodes if n.node_id == nid), None)
                if existing:
                    existing.hostname = hostname or existing.hostname
                    existing.os_name = os_name or existing.os_name
                    existing.status = "online"
                    existing.cpu_load = float(cpu_load)
                    existing.ram_free_mb = int(ram_free_mb)
                    existing.disk_free_gb = float(disk_free_gb)
                    if capabilities is not None:
                        existing.capabilities = list(capabilities)
                    existing.last_seen = now
                    rec = existing
                else:
                    rec = DesktopNode(
                        node_id=nid,
                        hostname=(hostname or "desktop-node").strip(),
                        os_name=(os_name or "Unknown OS").strip(),
                        label=(label or "My Computer").strip(),
                        status="online",
                        cpu_load=float(cpu_load),
                        ram_free_mb=int(ram_free_mb),
                        disk_free_gb=float(disk_free_gb),
                        capabilities=list(capabilities or ["sysinfo", "shell", "files"]),
                        last_seen=now,
                    )
                    nodes.append(rec)
                self._save_nodes(nodes)
                return asdict(rec)

    def list_nodes(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(n) for n in self._load_nodes()]

    def enqueue_command(self, node_id: str, action: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with self._lock:
                nodes = self._load_nodes()
                if not any(n.node_id == node_id for n in nodes):
                    raise ValueError(f"Desktop node '{node_id}' is not registered.")
                cmds = self._load_cmds()
                cmd = {
                    "cmd_id": uuid.uuid4().hex[:10],
                    "node_id": node_id,
                    "action": (action or "sysinfo").strip(),
                    "payload": payload or {},
                    "status": "pending",
                    "output": "",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "completed_at": "",
                }
                cmds.append(cmd)
                self._save_cmds(cmds[-200:])
                return cmd

    def poll_pending(self, node_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            cmds = self._load_cmds()
            pending = [c for c in cmds if c.get("node_id") == node_id and c.get("status") == "pending"]
            for c in pending:
                c["status"] = "dispatched"
            if pending:
                self._save_cmds(cmds)
            return pending

    def submit_result(self, cmd_id: str, status: str = "completed", output: str = "") -> Optional[Dict[str, Any]]:
        with self._lock:
            cmds = self._load_cmds()
            for c in cmds:
                if c.get("cmd_id") == cmd_id:
                    c["status"] = (status or "completed").strip()
                    c["output"] = str(output or "")
                    c["completed_at"] = datetime.now(timezone.utc).isoformat()
                    self._save_cmds(cmds)
                    return c
            return None

    def list_commands(self, node_id: str = "") -> List[Dict[str, Any]]:
        with self._lock:
            cmds = self._load_cmds()
            if node_id:
                return [c for c in cmds if c.get("node_id") == node_id]
            return cmds
