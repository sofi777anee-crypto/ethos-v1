"""My Browser Extension Bridge (Phase 12 - v00.12.0): live browser tab sync & action queue."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid


@dataclass
class BrowserExtSession:
    ext_id: str
    browser_name: str = "Chromium"
    active_url: str = ""
    active_title: str = ""
    dom_preview: str = ""
    tabs: List[Dict[str, Any]] = field(default_factory=list)
    last_seen: str = ""


class BrowserExtensionBridge:
    """Bridges Ethos with the user's live Chrome/Edge browser via MV3 Extension + Rust Native Host."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir.resolve()
        self.sessions_file = (self.data_dir / "browser_ext_sessions.json").resolve()
        self.actions_file = (self.data_dir / "browser_ext_actions.json").resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        for fp, default in ((self.sessions_file, "[]"), (self.actions_file, "[]")):
            if not fp.exists():
                fp.write_text(default, encoding="utf-8")

    def _load_sessions(self) -> List[BrowserExtSession]:
        raw = json.loads(self.sessions_file.read_text(encoding="utf-8"))
        return [BrowserExtSession(**x) for x in raw]

    def _save_sessions(self, items: List[BrowserExtSession]) -> None:
        self.sessions_file.write_text(
            json.dumps([asdict(x) for x in items], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _load_actions(self) -> List[Dict[str, Any]]:
        return json.loads(self.actions_file.read_text(encoding="utf-8"))

    def _save_actions(self, items: List[Dict[str, Any]]) -> None:
        self.actions_file.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def sync_state(
        self,
        ext_id: str = "",
        browser_name: str = "Chromium",
        active_url: str = "",
        active_title: str = "",
        dom_preview: str = "",
        tabs: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            eid = (ext_id or "default_ext").strip()
            now = datetime.now(timezone.utc).isoformat()
            items = self._load_sessions()
            existing = next((s for s in items if s.ext_id == eid), None)
            if existing:
                existing.browser_name = browser_name or existing.browser_name
                existing.active_url = active_url or existing.active_url
                existing.active_title = active_title or existing.active_title
                if dom_preview:
                    existing.dom_preview = dom_preview[:4000]
                if tabs is not None:
                    existing.tabs = list(tabs)[:50]
                existing.last_seen = now
                rec = existing
            else:
                rec = BrowserExtSession(
                    ext_id=eid,
                    browser_name=(browser_name or "Chromium").strip(),
                    active_url=active_url.strip(),
                    active_title=active_title.strip(),
                    dom_preview=(dom_preview or "")[:4000],
                    tabs=list(tabs or [])[:50],
                    last_seen=now,
                )
                items.append(rec)
            self._save_sessions(items)
            return asdict(rec)

    def list_sessions(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(s) for s in self._load_sessions()]

    def enqueue_action(self, ext_id: str, action: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with self._lock:
                if not any(s.ext_id == ext_id for s in self._load_sessions()):
                    raise ValueError(f"Browser extension '{ext_id}' is not connected.")
                actions = self._load_actions()
                act = {
                    "action_id": uuid.uuid4().hex[:10],
                    "ext_id": ext_id,
                    "action": (action or "extract_dom").strip(),
                    "payload": payload or {},
                    "status": "pending",
                    "result": "",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "completed_at": "",
                }
                actions.append(act)
                self._save_actions(actions[-200:])
                return act

    def poll_pending(self, ext_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            actions = self._load_actions()
            pending = [a for a in actions if a.get("ext_id") == ext_id and a.get("status") == "pending"]
            for a in pending:
                a["status"] = "dispatched"
            if pending:
                self._save_actions(actions)
            return pending

    def submit_result(self, action_id: str, status: str = "completed", result: str = "") -> Optional[Dict[str, Any]]:
        with self._lock:
            actions = self._load_actions()
            for a in actions:
                if a.get("action_id") == action_id:
                    a["status"] = (status or "completed").strip()
                    a["result"] = str(result or "")
                    a["completed_at"] = datetime.now(timezone.utc).isoformat()
                    self._save_actions(actions)
                    return a
            return None

    def list_actions(self, ext_id: str = "") -> List[Dict[str, Any]]:
        with self._lock:
            actions = self._load_actions()
            if ext_id:
                return [a for a in actions if a.get("ext_id") == ext_id]
            return actions
