"""Per-task checkpoint store with a resumable-task index.

Each session's payload is stored in its own JSON file under
``<data_dir>/checkpoints/session_<safe_session_id>.json``. Starting a new task
never overwrites an older resumable task; ``index.json`` tracks them while the
legacy ``latest.json`` keeps the most recent payload for compatibility.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional


_SAFE_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_ACTIVE_STEP_STATUSES = ("pending", "in_progress")
_INDEX_LOCK = threading.RLock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_session_id(session_id: str) -> str:
    raw = str(session_id or "")
    if raw and _SAFE_SESSION_ID.match(raw):
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"h_{digest}"


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path) -> Optional[Any]:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None


class CheckpointStore:
    """Stores one resumable checkpoint per session and indexes them."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.checkpoints_dir = self.data_dir / "checkpoints"
        self.index_path = self.checkpoints_dir / "index.json"
        self.latest_path = self.checkpoints_dir / "latest.json"

    def session_path(self, session_id: str) -> Path:
        return self.checkpoints_dir / f"session_{_safe_session_id(session_id)}.json"

    @staticmethod
    def _remaining_steps(payload: Dict[str, Any]) -> int:
        plan = payload.get("plan")
        steps = plan.get("steps") if isinstance(plan, dict) else None
        if not isinstance(steps, list):
            return 0
        return sum(
            1
            for step in steps
            if isinstance(step, dict)
            and str(step.get("status") or "pending") in _ACTIVE_STEP_STATUSES
        )

    @classmethod
    def _has_remaining_steps(cls, payload: Dict[str, Any]) -> bool:
        plan = payload.get("plan")
        steps = plan.get("steps") if isinstance(plan, dict) else None
        if not isinstance(steps, list):
            return False
        return any(
            isinstance(step, dict)
            and str(step.get("status") or "pending") in _ACTIVE_STEP_STATUSES
            for step in steps
        )

    def _load_index(self) -> List[Dict[str, Any]]:
        raw = _read_json(self.index_path)
        if not isinstance(raw, list):
            return []
        return [
            entry
            for entry in raw
            if isinstance(entry, dict) and entry.get("session_id")
        ]

    def save(self, session_id: str, payload: Dict[str, Any]) -> Path:
        data = dict(payload or {})
        sid = str(session_id or data.get("session_id") or "")
        if sid:
            data["session_id"] = sid
        saved_at = data.get("saved_at") or _now_iso()
        data["saved_at"] = saved_at
        plan = data.get("plan") if isinstance(data.get("plan"), dict) else {}
        entry = {
            "session_id": sid,
            "goal": str(data.get("goal") or plan.get("goal") or ""),
            "remaining_steps": self._remaining_steps(data),
            "saved_at": str(saved_at),
            "status": str(data.get("status") or plan.get("status") or "active"),
        }
        with _INDEX_LOCK:
            path = self.session_path(sid)
            _atomic_write_json(path, data)
            _atomic_write_json(self.latest_path, data)
            entries = [
                existing
                for existing in self._load_index()
                if str(existing.get("session_id")) != sid
            ]
            entries.append(entry)
            entries.sort(key=lambda e: str(e.get("saved_at") or ""), reverse=True)
            _atomic_write_json(self.index_path, entries)
        return path

    def load_latest(self, session_id: str = "") -> Optional[Dict[str, Any]]:
        path = self.session_path(session_id) if session_id else self.latest_path
        raw = _read_json(path)
        return raw if isinstance(raw, dict) else None

    @classmethod
    def _is_resumable(cls, payload: Dict[str, Any]) -> bool:
        status = str(payload.get("status") or "")
        if not status:
            plan = payload.get("plan")
            status = str(plan.get("status") or "") if isinstance(plan, dict) else ""
        return status == "active" and cls._has_remaining_steps(payload)

    def list_resumable(self) -> List[Dict[str, Any]]:
        with _INDEX_LOCK:
            entries = self._load_index()
            kept: List[Dict[str, Any]] = []
            resumable: List[Dict[str, Any]] = []
            stale_dropped = False
            for entry in entries:
                sid = str(entry.get("session_id") or "")
                payload = self.load_latest(sid)
                if payload is None:
                    stale_dropped = True
                    continue
                kept.append(entry)
                if self._is_resumable(payload):
                    resumable.append(dict(entry))
            if stale_dropped:
                _atomic_write_json(self.index_path, kept)
            resumable.sort(key=lambda e: str(e.get("saved_at") or ""), reverse=True)
            return resumable
