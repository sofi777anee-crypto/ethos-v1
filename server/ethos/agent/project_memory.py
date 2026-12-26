"""Project Memory Learning Loop with conflict resolution and workspace-based auto detection."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional
from uuid import uuid4

from .long_term_memory import (
    content_tokens,
    contradicts,
    normalize_text,
    similarity,
    to_utc_iso,
)


_PROJECT_MARKERS: Dict[str, float] = {
    ".git": 5.0,
    "pyproject.toml": 4.0,
    "requirements.txt": 3.5,
    "setup.py": 3.5,
    "package.json": 4.0,
    "cargo.toml": 4.0,
    "go.mod": 4.0,
    "pom.xml": 4.0,
    "build.gradle": 4.0,
    "build.gradle.kts": 4.0,
    "index.html": 2.0,
}
_SKIP_DIRS = {
    "node_modules", ".git", ".venv", "venv", "__pycache__", "dist", "build",
    "target", ".gradle", ".kotlin", ".idea", "assets", "vendor",
}


def _sanitize_project_id(project_id: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_\-\u0600-\u06FF]", "_", (project_id or "").strip())
    clean = clean.strip("_")
    if not clean:
        raise ValueError("Invalid project_id.")
    return clean[:80]


def _project_markers(directory: Path) -> List[str]:
    found: List[str] = []
    try:
        for child in directory.iterdir():
            name = child.name.lower()
            if name in _PROJECT_MARKERS:
                found.append(name)
    except OSError:
        return []
    return found


def detect_project_id(workspace_dir: Path, hint: str = "", *, allow_fallback: bool = True) -> str:
    """Infers a stable project id from the workspace layout and optional user hint.

    Priority: an explicit project folder whose name appears in the hint, then the
    nearest manifest/repository marker, then (when ``allow_fallback``) a folder
    matching the hint or the workspace directory name. With ``allow_fallback``
    disabled, ``""`` is returned when there is no real project evidence, which
    prevents unrelated isolated workspaces from sharing a generic project id.
    """
    root = Path(workspace_dir).resolve()
    hint_norm = normalize_text(hint)
    hint_tokens = content_tokens(hint, drop_stopwords=True)
    candidates: List[tuple[float, str, Path]] = []

    def consider(directory: Path, depth: int) -> None:
        markers = _project_markers(directory)
        if not markers:
            return
        score = max(_PROJECT_MARKERS.get(m, 1.0) for m in markers)
        # Deeper folders are slightly less likely to be the active project.
        score -= depth * 0.25
        name = directory.name
        name_norm = normalize_text(name)
        name_tokens = content_tokens(name, drop_stopwords=True)
        if name_tokens and name_tokens & hint_tokens:
            score += 6.0
        elif name_norm and len(name_norm) >= 3 and name_norm in hint_norm:
            score += 5.0
        candidates.append((score, name, directory))

    try:
        consider(root, 0)
    except Exception:
        pass
    try:
        for dirpath, dirnames, _filenames in __import__("os").walk(root):
            current = Path(dirpath)
            try:
                depth = len(current.relative_to(root).parts)
            except ValueError:
                continue
            if depth >= 3:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if d.lower() not in _SKIP_DIRS and not d.startswith(".")]
            for d in dirnames:
                consider(current / d, depth + 1)
    except Exception:
        pass

    if not candidates:
        # No manifest anywhere: prefer a hint-matching folder name.
        if hint_tokens:
            try:
                for dirpath, dirnames, _ in __import__("os").walk(root):
                    depth = len(Path(dirpath).relative_to(root).parts)
                    if depth >= 2:
                        dirnames[:] = []
                        continue
                    for d in dirnames:
                        if d.lower() in _SKIP_DIRS or d.startswith("."):
                            continue
                        toks = content_tokens(d, drop_stopwords=True)
                        if toks and toks & hint_tokens:
                            return _sanitize_project_id(d)
            except Exception:
                pass
        if not allow_fallback:
            return ""
        base = root.name.strip() or "default"
        return _sanitize_project_id(base)

    candidates.sort(key=lambda item: (-item[0], len(item[2].relative_to(root).parts), item[1]))
    best_score, best_name, _best_dir = candidates[0]
    # If there is no hint match and the workspace root is itself a project, keep
    # the root name so memory stays attached to the whole workspace.
    root_name = root.name.strip() or "default"
    if best_score < 3.0 and any(c[2] == root for c in candidates):
        root_entry = next(c for c in candidates if c[2] == root)
        if root_entry[0] >= best_score - 0.5:
            best_name = root_name
    return _sanitize_project_id(best_name)


def detect_active_project(workspace_dir: Path, hint: str = "") -> str:
    """Project id only when the workspace/hint shows real project evidence, else ``""``."""
    return detect_project_id(workspace_dir, hint=hint, allow_fallback=False)


class ProjectMemoryStore:
    """Stores, distills, and recalls learned facts, preferences, and decisions per project."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir.resolve()
        self.mem_dir = (self.data_dir / "project_memories").resolve()
        self.mem_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    @staticmethod
    def _safe_pid(project_id: str) -> str:
        return _sanitize_project_id(project_id)

    @staticmethod
    def detect_project_id(workspace_dir: Path, hint: str = "") -> str:
        return detect_project_id(workspace_dir, hint=hint)

    @staticmethod
    def detect_active_project(workspace_dir: Path, hint: str = "") -> str:
        return detect_active_project(workspace_dir, hint=hint)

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
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"project_id": project_id, "learn_count": 0, "items": [], "updated_at": ""}
            return data
        except (OSError, ValueError):
            return {"project_id": project_id, "learn_count": 0, "items": [], "updated_at": ""}

    def _save(self, project_id: str, data: Dict[str, Any]) -> None:
        fp = self._file_for(project_id)
        tmp = fp.with_name(fp.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(fp)

    def learn(
        self,
        project_id: str,
        category: str,
        content: str,
        source: str = "turn",
        key: str = "",
        confidence: float = 0.75,
    ) -> Dict[str, Any]:
        txt = " ".join(str(content or "").split()).strip()[:600]
        if not txt:
            raise ValueError("Memory content cannot be empty.")
        cat = (category or "fact").strip().lower()[:40] or "fact"
        clean_key = normalize_text(key)[:160] if key else ""
        conf = round(max(0.0, min(1.0, float(confidence))), 3)
        with self._lock:
            return self._learn_locked(project_id, cat, txt, source, clean_key, conf)

    def _learn_locked(
        self,
        project_id: str,
        cat: str,
        txt: str,
        source: str,
        clean_key: str,
        conf: float,
    ) -> Dict[str, Any]:
        data = self._load(project_id)
        items: List[Dict[str, Any]] = data.setdefault("items", [])
        now = datetime.now(timezone.utc).isoformat()
        norm = normalize_text(txt)

        for existing in items:
            if not existing.get("active", True):
                continue
            if normalize_text(existing.get("content", "")) == norm and existing.get("category") == cat:
                existing["hits"] = int(existing.get("hits", 1)) + 1
                existing["confidence"] = round(min(1.0, float(existing.get("confidence", 0.75)) + 0.03), 3)
                existing["updated_at"] = now
                data["updated_at"] = now
                self._save(project_id, data)
                return {**existing, "status": "exists", "superseded": []}

        conflicts: List[Dict[str, Any]] = []
        for existing in items:
            if not existing.get("active", True):
                continue
            old_key = normalize_text(existing.get("key", "")) if existing.get("key") else ""
            if clean_key and old_key and clean_key == old_key:
                conflicts.append(existing)
            elif existing.get("category") == cat and contradicts(txt, existing.get("content", ""), cat):
                conflicts.append(existing)

        entry = {
            "id": uuid4().hex[:8],
            "category": cat,
            "key": clean_key,
            "content": txt,
            "source": source,
            "confidence": conf,
            "hits": 1,
            "active": True,
            "valid_from": now,
            "valid_to": "",
            "superseded_by": "",
            "created_at": now,
            "updated_at": now,
        }
        superseded: List[Dict[str, Any]] = []
        for old in conflicts:
            old["active"] = False
            old["valid_to"] = now
            old["superseded_by"] = entry["id"]
            old["updated_at"] = now
            superseded.append({"id": old.get("id"), "content": old.get("content"), "category": old.get("category")})
        items.append(entry)
        data["items"] = items[-150:]
        data["learn_count"] = int(data.get("learn_count", 0)) + 1
        data["updated_at"] = now
        self._save(project_id, data)
        return {**entry, "status": "updated" if superseded else "added", "superseded": superseded}

    def forget(self, project_id: str, item_id: str = "", content: str = "") -> Dict[str, Any]:
        with self._lock:
            data = self._load(project_id)
            items = data.get("items", [])
            now = datetime.now(timezone.utc).isoformat()
            removed: List[str] = []
            target_norm = normalize_text(content) if content else ""
            for item in items:
                if not item.get("active", True):
                    continue
                if (item_id and item.get("id") == item_id) or (
                    target_norm and normalize_text(item.get("content", "")) == target_norm
                ):
                    item["active"] = False
                    item["valid_to"] = now
                    item["updated_at"] = now
                    removed.append(item.get("id", ""))
            if removed:
                data["updated_at"] = now
                self._save(project_id, data)
            return {"status": "forgotten" if removed else "not_found", "forgotten": len(removed), "ids": removed}

    def clear(self, project_id: str) -> None:
        with self._lock:
            self._save(
                project_id,
                {
                    "project_id": project_id,
                    "learn_count": 0,
                    "items": [],
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
            )

    def recall(
        self,
        project_id: str,
        query: str = "",
        limit: int = 8,
        *,
        include_inactive: bool = False,
        since: Any = "",
        until: Any = "",
    ) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._load(project_id)
        items = list(data.get("items", []))
        if not items:
            return []
        q_tokens = content_tokens(query, drop_stopwords=True) if (query or "").strip() else set()
        since_iso = to_utc_iso(since)
        until_iso = to_utc_iso(until, end_of_day=True)
        scored = []
        for idx, it in enumerate(items):
            if not include_inactive and not it.get("active", True):
                continue
            updated = str(it.get("updated_at") or it.get("created_at") or "")
            if since_iso and updated < since_iso:
                continue
            if until_iso and updated > until_iso:
                continue
            txt_tokens = content_tokens(it.get("content", ""), drop_stopwords=True)
            overlap = len(q_tokens & txt_tokens) if q_tokens else 0
            if q_tokens and overlap == 0:
                continue
            score = overlap * 5.0 + int(it.get("hits", 1)) + float(it.get("confidence", 0.75)) + (idx * 0.001)
            scored.append((score, it))
        scored.sort(key=lambda x: -x[0])
        return [it for _, it in scored[: max(1, min(int(limit or 8), 50))]]

    def distill_turn(
        self,
        project_id: str,
        user_input: str,
        final_text: str,
        modified_files: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        learned: List[Dict[str, Any]] = []
        u_txt = (user_input or "").strip()
        pref_markers = (
            "always ", "prefer ", "never ", "must ", "use ", "دائما", "دائماً",
            "يفضل", "لا تستخدم", "استخدم",
        )
        if u_txt and any(m in u_txt.lower() for m in pref_markers):
            learned.append(
                self.learn(project_id, "preference", u_txt[:260], source="auto_distill", confidence=0.7)
            )

        if modified_files:
            names = sorted({Path(p).name for p in modified_files if p})[:5]
            if names:
                learned.append(
                    self.learn(
                        project_id,
                        "files",
                        f"Updated project files: {', '.join(names)}",
                        source="auto_distill",
                        key="updated_files",
                        confidence=0.75,
                    )
                )

        if not learned and u_txt and len(final_text or "") > 20:
            learned.append(
                self.learn(
                    project_id,
                    "lesson",
                    f"Task: {u_txt[:120]} -> Outcome: {(final_text or '')[:140]}",
                    source="auto_distill",
                    confidence=0.6,
                )
            )
        return learned

    def format_for_prompt(self, project_id: str, query: str = "", max_chars: int = 1200) -> str:
        recalled = self.recall(project_id, query=query, limit=6)
        if not recalled and (query or "").strip():
            # The user's wording may not overlap stored facts; project rules,
            # decisions and preferences still belong in context for the project.
            recalled = self.recall(project_id, query="", limit=6)
        if not recalled:
            return ""
        lines = [f'<project_learned_memory project_id="{project_id}">']
        used = 0
        for item in recalled:
            date = str(item.get("updated_at") or item.get("created_at") or "")[:10]
            conf = float(item.get("confidence", 0.75))
            line = (
                f"- [{item.get('category', 'fact')}|ثقة={conf:.2f}|{date}]: {item.get('content', '')}"
            )
            if used + len(line) > max_chars:
                break
            lines.append(line)
            used += len(line)
        lines.append("</project_learned_memory>")
        return "\n".join(lines)

    def list_active(self, project_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._load(project_id)
        return [it for it in data.get("items", []) if it.get("active", True)]
