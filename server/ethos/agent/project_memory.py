"""Project Memory Learning Loop (Phase 14 - v00.14.0): per-project persistent learning & recall."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional
import uuid


class ProjectMemoryStore:
    """Stores, distills, and recalls learned facts, preferences, and decisions per project."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir.resolve()
        self.mem_dir = (self.data_dir / "project_memories").resolve()
        self.mem_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    @staticmethod
    def _safe_pid(project_id: str) -> str:
        clean = re.sub(r"[^a-zA-Z0-9_-]", "_", (project_id or "").strip())
        if not clean:
            raise ValueError("Invalid project_id.")
        return clean

    def _file_for(self, project_id: str) -> Path:
        pid = self._safe_pid(project_id)
        fp = (self.mem_dir / f"{pid}.json").resolve()
        if not fp.is_relative_to(self.mem_dir):
            raise PermissionError("Invalid project memory path.")
        return fp

    def _load(self, project_id: str) -> Dict[str, Any]:
        fp = self._file_for(project_id)
        if not fp.exists():
            return {"project_id": project_id, "learn_count": 0, "items": [], "updated_at": ""}
        return json.loads(fp.read_text(encoding="utf-8"))

    def _save(self, project_id: str, data: Dict[str, Any]) -> None:
        fp = self._file_for(project_id)
        fp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def learn(
        self,
        project_id: str,
        category: str,
        content: str,
        source: str = "turn",
    ) -> Dict[str, Any]:
        txt = (content or "").strip()
        if not txt:
            raise ValueError("Memory content cannot be empty.")
        cat = (category or "fact").strip().lower()
        with self._lock:
            return self._learn_locked(project_id, cat, txt, source)

    def _learn_locked(self, project_id: str, cat: str, txt: str, source: str) -> Dict[str, Any]:
        data = self._load(project_id)
        items: List[Dict[str, Any]] = data.setdefault("items", [])

        for existing in items:
            if existing.get("content", "").strip().lower() == txt.lower() and existing.get("category") == cat:
                existing["hits"] = int(existing.get("hits", 1)) + 1
                existing["updated_at"] = datetime.now(timezone.utc).isoformat()
                data["updated_at"] = existing["updated_at"]
                self._save(project_id, data)
                return existing

        now = datetime.now(timezone.utc).isoformat()
        entry = {
            "id": uuid.uuid4().hex[:8],
            "category": cat,
            "content": txt[:500],
            "source": source,
            "hits": 1,
            "created_at": now,
            "updated_at": now,
        }
        items.append(entry)
        data["items"] = items[-100:]
        data["learn_count"] = int(data.get("learn_count", 0)) + 1
        data["updated_at"] = now
        self._save(project_id, data)
        return entry

    def clear(self, project_id: str) -> None:
        with self._lock:
            self._save(project_id, {"project_id": project_id, "learn_count": 0, "items": [], "updated_at": datetime.now(timezone.utc).isoformat()})

    def recall(self, project_id: str, query: str = "", limit: int = 8) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._load(project_id)
        items = list(data.get("items", []))
        if not items:
            return []
        q_tokens = set(re.findall(r"[a-zA-Z0-9_\u0600-\u06FF]{2,}", (query or "").lower()))
        scored = []
        for idx, it in enumerate(items):
            txt_tokens = set(re.findall(r"[a-zA-Z0-9_\u0600-\u06FF]{2,}", it.get("content", "").lower()))
            overlap = len(q_tokens & txt_tokens) if q_tokens else 0
            score = overlap * 5 + int(it.get("hits", 1)) + (idx * 0.01)
            scored.append((score, it))
        scored.sort(key=lambda x: -x[0])
        return [it for _, it in scored[: max(1, min(int(limit or 8), 30))]]

    def distill_turn(
        self,
        project_id: str,
        user_input: str,
        final_text: str,
        modified_files: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        learned: List[Dict[str, Any]] = []
        u_txt = (user_input or "").strip()
        pref_markers = ("always ", "prefer ", "never ", "must ", "use ", "دائما", "يفضل", "لا تستخدم", "استخدم")
        if u_txt and any(m in u_txt.lower() for m in pref_markers):
            learned.append(self.learn(project_id, "preference", u_txt[:260], source="auto_distill"))

        if modified_files:
            names = sorted({Path(p).name for p in modified_files if p})[:5]
            if names:
                learned.append(
                    self.learn(project_id, "files", f"Updated project files: {', '.join(names)}", source="auto_distill")
                )

        if not learned and u_txt and len(final_text or "") > 20:
            learned.append(
                self.learn(
                    project_id,
                    "lesson",
                    f"Task: {u_txt[:120]} -> Outcome: {(final_text or '')[:140]}",
                    source="auto_distill",
                )
            )
        return learned

    def format_for_prompt(self, project_id: str, query: str = "", max_chars: int = 1200) -> str:
        recalled = self.recall(project_id, query=query, limit=6)
        if not recalled:
            return ""
        lines = [f'<project_learned_memory project_id="{project_id}">']
        used = 0
        for item in recalled:
            line = f"- [{item.get('category', 'fact')}]: {item.get('content', '')}"
            if used + len(line) > max_chars:
                break
            lines.append(line)
            used += len(line)
        lines.append("</project_learned_memory>")
        return "\n".join(lines)
