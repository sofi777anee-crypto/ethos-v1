"""Dual persistent memory (MEMORY.md / USER.md), conversation memory, and SQLite FTS5 session search."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import sqlite3
from typing import Any, Dict, List, Optional
import uuid

from .db import managed_connection


@dataclass
class Message:
    role: str  # "system", "user", "assistant", "tool"
    content: str
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_call_id: Optional[str] = None
    name: Optional[str] = None
    images: Optional[List[Dict[str, str]]] = None
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {"role": self.role, "content": self.content}
        if self.tool_calls:
            data["tool_calls"] = self.tool_calls
        if self.tool_call_id:
            data["tool_call_id"] = self.tool_call_id
        if self.name:
            data["name"] = self.name
        if self.images:
            data["images"] = self.images
        return data


class ConversationMemory:
    """Manages short-term conversation history with sliding window & compression support."""

    def __init__(self, max_messages: int = 40) -> None:
        self.max_messages = max_messages
        self._messages: List[Message] = []

    def add(self, message: Message) -> None:
        self._messages.append(message)
        if len(self._messages) > self.max_messages:
            self._messages = self._messages[-self.max_messages :]

    def get_messages(self) -> List[Message]:
        return list(self._messages)

    def replace_with_summary(self, summary: str, keep_last: int = 4) -> None:
        tail = self._messages[-keep_last:] if keep_last > 0 else []
        self._messages = [
            Message(role="assistant", content=f"[ملخص السياق السابق]\n{summary}")
        ] + tail

    def clear(self) -> None:
        self._messages.clear()


class MarkdownMemoryStore:
    """Hermes-style dual Markdown memory store (MEMORY.md & USER.md) with § delimiters."""

    DELIMITER = "\n§\n"

    def __init__(self, memories_dir: Path, max_chars: int = 12000) -> None:
        self.memories_dir = memories_dir.resolve()
        self.memories_dir.mkdir(parents=True, exist_ok=True)
        self.max_chars = max_chars
        self.agent_file = self.memories_dir / "MEMORY.md"
        self.user_file = self.memories_dir / "USER.md"
        for f in (self.agent_file, self.user_file):
            if not f.exists():
                f.write_text("", encoding="utf-8")

    def _file_for(self, target: str) -> Path:
        t = target.lower().strip()
        if t in ("user", "user_profile", "profile"):
            return self.user_file
        return self.agent_file

    def read_entries(self, target: str = "memory") -> List[str]:
        raw = self._file_for(target).read_text(encoding="utf-8").strip()
        if not raw:
            return []
        return [e.strip() for e in raw.split("§") if e.strip()]

    def _write_entries(self, target: str, entries: List[str]) -> None:
        content = self.DELIMITER.join(entries)
        self._file_for(target).write_text(content, encoding="utf-8")

    def add(self, target: str, content: str) -> Dict[str, Any]:
        entries = self.read_entries(target)
        entry = content.strip()
        if entry in entries:
            return {"status": "exists", "target": target, "count": len(entries)}
        entries.append(entry)
        joined = self.DELIMITER.join(entries)
        if len(joined) > self.max_chars:
            return {"error": f"Memory capacity exceeded ({len(joined)}/{self.max_chars} chars). Remove old entries first."}
        self._write_entries(target, entries)
        return {"status": "added", "target": target, "count": len(entries), "chars": len(joined)}

    def patch(self, target: str, old_text: str, new_text: str) -> Dict[str, Any]:
        entries = self.read_entries(target)
        updated = False
        for i, entry in enumerate(entries):
            if old_text in entry:
                entries[i] = entry.replace(old_text, new_text.strip())
                updated = True
                break
        if not updated:
            return {"error": f"No entry matched '{old_text}' in {target}."}
        self._write_entries(target, entries)
        return {"status": "patched", "target": target}

    def remove(self, target: str, old_text: str) -> Dict[str, Any]:
        entries = self.read_entries(target)
        new_entries = [e for e in entries if old_text not in e]
        if len(new_entries) == len(entries):
            return {"error": f"No entry matched '{old_text}' in {target}."}
        self._write_entries(target, new_entries)
        return {"status": "removed", "target": target, "remaining": len(new_entries)}

    def format_for_prompt(self) -> str:
        sections: List[str] = []
        for target, label in (("memory", "MEMORY"), ("user", "USER PROFILE")):
            entries = self.read_entries(target)
            if entries:
                body = "\n- ".join(entries)
                total_chars = sum(len(e) for e in entries)
                pct = int((total_chars / self.max_chars) * 100)
                sections.append(f"[{label} ({pct}% | {total_chars}/{self.max_chars} chars)]\n- {body}")
        return "\n\n".join(sections)


class SessionStore:
    """SQLite + FTS5 persistent session & cross-session search store (Hermes-style)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _init_db(self) -> None:
        with managed_connection(self._connect()) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    title TEXT DEFAULT ''
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS session_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS session_messages_fts
                USING fts5(session_id, role, content)
                """
            )
            existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()}
            conn.execute("""CREATE TABLE IF NOT EXISTS turn_presentations (
                session_id TEXT NOT NULL, timestamp TEXT NOT NULL, ui_json TEXT NOT NULL,
                PRIMARY KEY (session_id, timestamp))""")
            for col_def in (
                ("pinned", "INTEGER DEFAULT 0"),
                ("starred", "INTEGER DEFAULT 0"),
                ("archived", "INTEGER DEFAULT 0"),
                ("project_name", "TEXT DEFAULT ''"),
                ("collaborators", "TEXT DEFAULT '[]'"),
                ("title_source", "TEXT DEFAULT 'auto'"),
                ("share_mode", "TEXT DEFAULT 'only_me'"),
                ("share_token", "TEXT DEFAULT ''"),
            ):
                if col_def[0] not in existing_cols:
                    conn.execute(f"ALTER TABLE sessions ADD COLUMN {col_def[0]} {col_def[1]}")
            conn.commit()

    def new_session(self, title: str = "") -> str:
        sid = uuid.uuid4().hex[:12]
        now = datetime.now(timezone.utc).isoformat()
        with managed_connection(self._connect()) as conn:
            conn.execute(
                "INSERT INTO sessions (session_id, created_at, title) VALUES (?, ?, ?)",
                (sid, now, title),
            )
            conn.commit()
        return sid

    def log_message(self, session_id: str, message: Message) -> None:
        if not message.content or not message.content.strip():
            return
        with managed_connection(self._connect()) as conn:
            conn.execute(
                "INSERT INTO session_messages (session_id, role, content, timestamp) VALUES (?, ?, ?, ?)",
                (session_id, message.role, message.content, message.timestamp),
            )
            conn.execute(
                "INSERT INTO session_messages_fts (session_id, role, content) VALUES (?, ?, ?)",
                (session_id, message.role, message.content),
            )
            conn.commit()

    def search_sessions(self, query: str, limit: int = 8, session_id: str = "") -> List[Dict[str, Any]]:
        q = query.strip()
        if not q:
            return []
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    """
                    SELECT session_id, role, snippet(session_messages_fts, 2, '[', ']', '...', 16) AS snippet
                    FROM session_messages_fts
                    WHERE session_messages_fts MATCH ?
                      AND (? = '' OR session_id = ?)
                    LIMIT ?
                    """,
                    (q, session_id, session_id, limit),
                ).fetchall()
            except sqlite3.OperationalError:
                rows = conn.execute(
                    """
                    SELECT session_id, role, substr(content, 1, 200) AS snippet
                    FROM session_messages
                    WHERE content LIKE ? AND (? = '' OR session_id = ?)
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (f"%{q}%", session_id, session_id, limit),
                ).fetchall()
        return [dict(r) for r in rows]

    def recall_within_budget(self, query: str, max_chars: int = 3000, session_id: str = "") -> Dict[str, Any]:
        """Recalls matching messages, restricted to one conversation when session_id is provided."""
        hits = self.search_sessions(query, limit=25, session_id=session_id)
        if not hits and len(query.split()) > 1:
            seen = set()
            for tok in query.split():
                if len(tok) > 1:
                    for h in self.search_sessions(tok, limit=10, session_id=session_id):
                        key = (h.get("session_id", ""), (h.get("content") or h.get("snippet") or ""))
                        if key not in seen:
                            seen.add(key)
                            hits.append(h)
        selected: List[Dict[str, Any]] = []
        used = 0
        for h in hits:
            snippet = str((h.get("content") or h.get("snippet") or "")).strip()
            if not snippet:
                continue
            cost = len(snippet) + 40
            if used + cost > max_chars and selected:
                break
            selected.append(
                {
                    "session_id": h.get("session_id", ""),
                    "role": h.get("role", ""),
                    "content": snippet[: max(100, max_chars - used)],
                }
            )
            used += cost
        return {"query": query, "recalled_count": len(selected), "used_chars": used, "items": selected}

    def get_session_meta(self, session_id: str) -> Dict[str, Any]:
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT session_id, created_at, title, title_source, pinned, starred, archived, project_name, share_mode FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            return dict(row) if row else {
                "session_id": session_id, "title": "", "title_source": "auto", "pinned": 0, "starred": 0, "archived": 0, "project_name": "", "share_mode": "only_me"
            }

    def list_sessions(self, include_archived: bool = False, query: str = "") -> List[Dict[str, Any]]:
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            # Upgrade legacy sessions created with the placeholder title. This
            # also repairs sessions made before titles were derived from the
            # first user message.
            legacy = conn.execute(
                """SELECT s.session_id, m.content
                   FROM sessions s
                   JOIN session_messages m ON m.session_id = s.session_id
                   WHERE COALESCE(s.title_source, 'auto') != 'user'
                     AND COALESCE(s.title, '') IN ('', 'interactive')
                     AND m.role = 'user'
                   ORDER BY m.id ASC"""
            ).fetchall()
            seen = set()
            for row in legacy:
                sid = row[0]
                if sid in seen:
                    continue
                seen.add(sid)
                title = " ".join(str(row[1] or "").split()).strip()[:120]
                if title:
                    conn.execute("UPDATE sessions SET title = ?, title_source = 'auto' WHERE session_id = ?", (title, sid))
            if seen:
                conn.commit()
            q = """SELECT s.session_id, s.created_at, s.title, s.title_source, s.pinned, s.starred,
                       s.archived, s.project_name, COALESCE(s.share_mode, 'only_me') AS share_mode
                FROM sessions s
                WHERE EXISTS (
                    SELECT 1 FROM session_messages m
                    WHERE m.session_id = s.session_id AND m.role = 'user'
                )"""
            params: List[Any] = []
            if not include_archived:
                q += " AND COALESCE(s.archived, 0) = 0"
            clean_query = str(query or "").strip()
            if clean_query:
                like = f"%{clean_query}%"
                q += (
                    " AND (COALESCE(s.title, '') LIKE ? COLLATE NOCASE"
                    " OR COALESCE(s.project_name, '') LIKE ? COLLATE NOCASE"
                    " OR EXISTS (SELECT 1 FROM session_messages m2"
                    " WHERE m2.session_id = s.session_id AND COALESCE(m2.content, '') LIKE ? COLLATE NOCASE))"
                )
                params.extend([like, like, like])
            q += " ORDER BY COALESCE(s.pinned, 0) DESC, s.created_at DESC LIMIT 50"
            return [dict(r) for r in conn.execute(q, params).fetchall()]

    def title_session_from_first_message(self, session_id: str, content: str) -> Dict[str, Any]:
        """Give an untouched interactive session a useful title after its first user message."""
        title = " ".join(str(content or "").split()).strip()[:120]
        if not title:
            return self.get_session_meta(session_id)
        with managed_connection(self._connect()) as conn:
            conn.execute(
                """UPDATE sessions SET title = ?
                   WHERE session_id = ? AND COALESCE(title_source, 'auto') != 'user'
                     AND COALESCE(title, '') IN ('', 'interactive')""",
                (title, session_id),
            )
            conn.commit()
        return self.get_session_meta(session_id)

    def set_agent_title(self, session_id: str, title: str) -> Dict[str, Any]:
        """Store a model-generated title unless the user explicitly renamed it."""
        clean = " ".join(str(title or "").split()).strip()[:120]
        if not clean:
            return self.get_session_meta(session_id)
        with managed_connection(self._connect()) as conn:
            conn.execute(
                """UPDATE sessions SET title = ?, title_source = 'auto'
                   WHERE session_id = ? AND COALESCE(title_source, 'auto') != 'user'""",
                (clean, session_id),
            )
            conn.commit()
        return self.get_session_meta(session_id)

    def update_session_meta(
        self,
        session_id: str,
        title: Optional[str] = None,
        pinned: Optional[bool] = None,
        starred: Optional[bool] = None,
        archived: Optional[bool] = None,
        project_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        updates: List[str] = []
        vals: List[Any] = []
        if title is not None:
            updates.append("title = ?")
            vals.append(title.strip())
            updates.append("title_source = 'user'")
        if pinned is not None:
            updates.append("pinned = ?")
            vals.append(1 if pinned else 0)
        if starred is not None:
            updates.append("starred = ?")
            vals.append(1 if starred else 0)
        if archived is not None:
            updates.append("archived = ?")
            vals.append(1 if archived else 0)
        if project_name is not None:
            updates.append("project_name = ?")
            vals.append(project_name.strip())
        if updates:
            vals.append(session_id)
            with managed_connection(self._connect()) as conn:
                conn.execute(f"UPDATE sessions SET {', '.join(updates)} WHERE session_id = ?", vals)
                conn.commit()
        return self.get_session_meta(session_id)

    def session_ids_for_project(self, project_name: str) -> List[str]:
        name = (project_name or "").strip()
        if not name:
            return []
        with managed_connection(self._connect()) as conn:
            rows = conn.execute(
                """SELECT session_id FROM sessions
                   WHERE LOWER(TRIM(COALESCE(project_name, ''))) = LOWER(?)""",
                (name,),
            ).fetchall()
            return [str(row[0]) for row in rows]

    def rename_project_meta(self, old_name: str, new_name: str) -> int:
        old = (old_name or "").strip()
        if not old:
            return 0
        with managed_connection(self._connect()) as conn:
            cur = conn.execute(
                """UPDATE sessions SET project_name = ?
                   WHERE LOWER(TRIM(COALESCE(project_name, ''))) = LOWER(?)""",
                ((new_name or "").strip(), old),
            )
            conn.commit()
            return int(cur.rowcount or 0)

    def clear_project_meta(self, project_name: str) -> int:
        old = (project_name or "").strip()
        if not old:
            return 0
        with managed_connection(self._connect()) as conn:
            cur = conn.execute(
                """UPDATE sessions SET project_name = ''
                   WHERE LOWER(TRIM(COALESCE(project_name, ''))) = LOWER(?)""",
                (old,),
            )
            conn.commit()
            return int(cur.rowcount or 0)

    def delete_session(self, session_id: str) -> bool:
        with managed_connection(self._connect()) as conn:
            conn.execute("DELETE FROM session_messages_fts WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM session_messages WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM turn_presentations WHERE session_id = ?", (session_id,))
            cur = conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            conn.commit()
            return cur.rowcount > 0

    def get_session_share(self, session_id: str) -> Dict[str, str]:
        """Return the persisted public share state for one session."""
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT share_mode, share_token FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if not row:
            return {"share_mode": "only_me", "share_token": ""}
        mode = str(row["share_mode"] or "only_me")
        token = str(row["share_token"] or "") if mode == "public" else ""
        return {"share_mode": mode, "share_token": token}

    def set_session_share(self, session_id: str, mode: str) -> Dict[str, Any]:
        """Enable or revoke a read-only public link for one session.

        Enabling public access creates a fresh unguessable token; disabling
        clears it so old links stop working immediately.
        """
        clean_mode = "public" if str(mode or "").strip().lower() in ("public", "link", "anyone") else "only_me"
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT share_mode, share_token FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if not row:
                return {"ok": False, "share_mode": "only_me", "share_token": "", "error": "Conversation not found"}
            token = ""
            if clean_mode == "public":
                existing_token = str(row["share_token"] or "")
                already_public = str(row["share_mode"] or "only_me") == "public"
                token = existing_token if (already_public and existing_token) else secrets.token_urlsafe(18)
            conn.execute(
                "UPDATE sessions SET share_mode = ?, share_token = ? WHERE session_id = ?",
                (clean_mode, token, session_id),
            )
            conn.commit()
        return {"ok": True, "session_id": session_id, "share_mode": clean_mode, "share_token": token}

    def set_share_mode(self, session_id: str, mode: str) -> Dict[str, Any]:
        """Backward-compatible alias used by data controls."""
        return self.set_session_share(session_id, mode)

    def find_public_session(self, token: str) -> Optional[Dict[str, Any]]:
        """Resolve a public share token to its session metadata, if still public."""
        clean = str(token or "").strip()
        if not clean:
            return None
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                """SELECT session_id, created_at, title FROM sessions
                   WHERE share_token = ? AND COALESCE(share_mode, 'only_me') = 'public'
                   LIMIT 1""",
                (clean,),
            ).fetchone()
        return dict(row) if row else None

    def get_collaborators(self, session_id: str) -> List[Dict[str, str]]:
        with managed_connection(self._connect()) as conn:
            row = conn.execute(
                "SELECT collaborators FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if not row or not row[0]:
                return []
            try:
                data = json.loads(row[0])
                return data if isinstance(data, list) else []
            except Exception:
                return []

    def add_collaborator(self, session_id: str, email: str, role: str = "Editor") -> List[Dict[str, str]]:
        clean_email = email.strip()
        if not clean_email:
            return self.get_collaborators(session_id)
        collabs = self.get_collaborators(session_id)
        if not any(c.get("email") == clean_email for c in collabs):
            collabs.append({"email": clean_email, "role": role.strip() or "Editor"})
            with managed_connection(self._connect()) as conn:
                conn.execute(
                    "UPDATE sessions SET collaborators = ? WHERE session_id = ?",
                    (json.dumps(collabs, ensure_ascii=False), session_id),
                )
                conn.commit()
        return collabs

    def save_presentation(self, session_id: str, timestamp: str, ui: Dict[str, Any]) -> None:
        with managed_connection(self._connect()) as conn:
            conn.execute("INSERT OR REPLACE INTO turn_presentations VALUES (?, ?, ?)",
                         (session_id, timestamp, json.dumps(ui, ensure_ascii=False)))

    def get_presentations(self, session_id: str) -> Dict[str, Any]:
        with managed_connection(self._connect()) as conn:
            return {timestamp: json.loads(ui) for timestamp, ui in conn.execute(
                "SELECT timestamp, ui_json FROM turn_presentations WHERE session_id = ?", (session_id,))}

    def get_session_messages(self, session_id: str) -> List[Dict[str, Any]]:
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT role, content, timestamp FROM session_messages WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
            presentations = self.get_presentations(session_id)
            return [{**dict(r), "ui": presentations.get(r["timestamp"], {})} for r in rows]


    def branch_session(
        self,
        source_session_id: str,
        up_to_index: Optional[int] = None,
        new_title: str = "",
    ) -> Dict[str, Any]:
        """Creates a new parallel session branching from source_session_id up to message index."""
        orig_msgs = self.get_session_messages(source_session_id)
        if up_to_index is not None and up_to_index >= 0:
            sliced = orig_msgs[: up_to_index + 1]
        else:
            sliced = list(orig_msgs)
        orig_meta = self.get_session_meta(source_session_id)
        base_title = (orig_meta.get("title") or "Task").strip()
        final_title = new_title.strip() or f"{base_title} (Branch)"
        new_sid = self.new_session(title=final_title)
        for m in sliced:
            self.log_message(new_sid, Message(role=m["role"], content=m["content"]))
        if orig_meta.get("project_name"):
            self.update_session_meta(new_sid, project_name=orig_meta["project_name"])
        return {
            "session_id": new_sid,
            "title": final_title,
            "copied_messages": len(sliced),
            "messages": sliced,
        }
