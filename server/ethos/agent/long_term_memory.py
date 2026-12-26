"""Long-term structured memory: facts with conflict resolution, FTS5 recall, and episodic session summaries.

This builds on the simple Markdown memory and raw session transcript store:

* **Semantic facts** live in SQLite with scope (global/user/project), category,
  confidence, source and timestamps. When a new fact contradicts an older one
  (same explicit key or high token similarity inside the same scope/category),
  the older record is marked superseded with ``valid_to`` instead of being lost.
* **FTS5 retrieval** indexes normalized Arabic/English text (diacritics and
  hamza variants folded) and ranks hits by BM25 plus confidence/importance and
  recency.
* **Episodic memory** stores extractive summaries of long sessions with a
  deterministic confidence score and message-index sources, searchable by text
  and ISO time ranges.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Dict, Iterable, List, Optional

from .db import managed_connection


_ARABIC_MARKS = re.compile(r"[\u064B-\u0652\u0670\u0640]")
_TOKEN_RE = re.compile(r"[a-zA-Z0-9_\u0600-\u06FF]+")

_STOPWORDS = {
    # English
    "the", "and", "for", "with", "that", "this", "from", "have", "has", "was",
    "were", "are", "you", "your", "our", "but", "not", "can", "will", "would",
    "should", "into", "about", "then", "than", "them", "they", "its", "it's",
    "https", "http", "www", "com",
    # Arabic
    "في", "من", "على", "الى", "إلى", "عن", "مع", "هذا", "هذه", "ذلك", "التي",
    "الذي", "الذين", "كان", "كانت", "تم", "ثم", "او", "أو", "و", "ما", "لا",
    "نعم", "هو", "هي", "انا", "أنا", "نحن", "انت", "أنت", "كل", "بعد", "قبل",
    "قد", "لقد", "حتى", "اذا", "إذا", "عند", "لدى", "بين", "حول", "خلال",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_text(text: Any) -> str:
    s = _ARABIC_MARKS.sub("", str(text or "").lower())
    s = (
        s.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ى", "ي")
        .replace("ة", "ه")
    )
    s = re.sub(r"[^\w\u0600-\u06FF]+", " ", s)
    return " ".join(s.split())


def content_tokens(text: Any, *, drop_stopwords: bool = False) -> set[str]:
    tokens = {t for t in _TOKEN_RE.findall(normalize_text(text)) if len(t) >= 2 or t.isdigit()}
    if drop_stopwords:
        return {t for t in tokens if t not in _STOPWORDS}
    return tokens


def similarity(text_a: str, text_b: str) -> float:
    """Jaccard similarity on normalized tokens (all tokens kept so templated sentences match)."""
    a = content_tokens(text_a)
    b = content_tokens(text_b)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _fts_query(query: str) -> str:
    tokens = [t for t in _TOKEN_RE.findall(normalize_text(query)) if len(t) >= 2 or t.isdigit()]
    seen: List[str] = []
    for tok in tokens:
        if tok not in seen:
            seen.append(tok)
    return " OR ".join(f'"{t}"' for t in seen[:16])


_NEGATIONS = {
    "لا", "لن", "لم", "ليس", "مش", "بدون", "تجنب", "تجنبي", "لا", "ممنوع",
    "never", "not", "dont", "don", "t", "no", "without", "avoid", "stop",
}
_PREFERENCE_VERBS = {
    "افضل", "احب", "اكره", "ابغض", "اريد", "استخدم", "استعمل", "استخدام", "استعمال",
    "prefer", "prefers", "like", "likes", "love", "loves", "hate", "hates", "dislike",
    "use", "uses", "using", "want", "wants", "need", "needs", "always", "دايما", "دائما",
}


def object_tokens(text: str) -> set[str]:
    """Content tokens of a preference/instruction stripped from polarity and verb words."""
    return content_tokens(text, drop_stopwords=True) - _PREFERENCE_VERBS - _NEGATIONS


def contradicts(text_a: str, text_b: str, category: str = "") -> bool:
    """True when two active facts in the same scope conflict and the newer must win."""
    na, nb = normalize_text(text_a), normalize_text(text_b)
    if not na or not nb or na == nb:
        return False
    if similarity(text_a, text_b) >= 0.6:
        return True
    if (category or "").strip().lower() in ("preference", "instruction"):
        oa, ob = object_tokens(text_a), object_tokens(text_b)
        if oa and ob:
            inter = len(oa & ob)
            if inter >= 1 and inter / len(oa | ob) >= 0.5:
                return True
    return False


def _token_matches(query_tokens: set[str], text_tokens: set[str]) -> bool:
    """Exact overlap plus a conservative shared-prefix match (Arabic inflection: اسمي/اسم)."""
    if query_tokens & text_tokens:
        return True
    for q in query_tokens:
        if len(q) < 3:
            continue
        for t in text_tokens:
            if len(t) >= 3 and (q.startswith(t[:3]) or t.startswith(q[:3])):
                return True
    return False


def to_utc_iso(value: Any, *, end_of_day: bool = False) -> str:
    """Best-effort conversion of ISO dates, timestamps and epoch numbers to UTC ISO."""
    if value is None or value == "":
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        ts = float(value)
        if ts > 1e11:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    s = str(value).strip()
    if not s:
        return ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        s += "T23:59:59.999999+00:00" if end_of_day else "T00:00:00+00:00"
    elif s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _parse_tags(tags: Any) -> List[str]:
    if not tags:
        return []
    if isinstance(tags, str):
        raw = [t.strip() for t in re.split(r"[,،]", tags) if t.strip()]
    elif isinstance(tags, Iterable):
        raw = [str(t).strip() for t in tags if str(t).strip()]
    else:
        raw = [str(tags).strip()]
    out: List[str] = []
    for t in raw:
        clean = t[:40]
        if clean and clean not in out:
            out.append(clean)
    return out[:12]


class LongTermMemoryStore:
    """SQLite + FTS5 long-term memory with conflict resolution and episodic recall."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._fts = True
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            with managed_connection(self._connect()) as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS memories (
                        id TEXT PRIMARY KEY,
                        scope TEXT NOT NULL DEFAULT 'global',
                        project_id TEXT NOT NULL DEFAULT '',
                        session_id TEXT NOT NULL DEFAULT '',
                        category TEXT NOT NULL DEFAULT 'fact',
                        mem_key TEXT NOT NULL DEFAULT '',
                        content TEXT NOT NULL,
                        content_norm TEXT NOT NULL,
                        tags TEXT NOT NULL DEFAULT '[]',
                        source TEXT NOT NULL DEFAULT 'manual',
                        confidence REAL NOT NULL DEFAULT 0.8,
                        importance REAL NOT NULL DEFAULT 0.6,
                        hits INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        last_accessed_at TEXT NOT NULL DEFAULT '',
                        access_count INTEGER NOT NULL DEFAULT 0,
                        valid_from TEXT NOT NULL,
                        valid_to TEXT NOT NULL DEFAULT '',
                        superseded_by TEXT NOT NULL DEFAULT '',
                        active INTEGER NOT NULL DEFAULT 1
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_memories_scope ON memories(scope, project_id, active)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_memories_key ON memories(mem_key)")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS episodes (
                        id TEXT PRIMARY KEY,
                        session_id TEXT NOT NULL UNIQUE,
                        title TEXT NOT NULL DEFAULT '',
                        summary TEXT NOT NULL DEFAULT '',
                        topics TEXT NOT NULL DEFAULT '[]',
                        project_id TEXT NOT NULL DEFAULT '',
                        message_count INTEGER NOT NULL DEFAULT 0,
                        confidence REAL NOT NULL DEFAULT 0.6,
                        sources TEXT NOT NULL DEFAULT '[]',
                        started_at TEXT NOT NULL DEFAULT '',
                        ended_at TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                try:
                    conn.execute(
                        "CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5("
                        "id UNINDEXED, content_norm, category, tags, tokenize='unicode61')"
                    )
                    conn.execute(
                        "CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts USING fts5("
                        "id UNINDEXED, title, summary, topics, tokenize='unicode61')"
                    )
                except sqlite3.OperationalError:
                    self._fts = False
                conn.commit()

    # ------------------------------------------------------------------
    # Row helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _row_to_memory(row: Any) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "scope": row["scope"],
            "project_id": row["project_id"],
            "session_id": row["session_id"],
            "category": row["category"],
            "key": row["mem_key"],
            "content": row["content"],
            "tags": json.loads(row["tags"] or "[]"),
            "source": row["source"],
            "confidence": round(float(row["confidence"]), 3),
            "importance": round(float(row["importance"]), 3),
            "hits": int(row["hits"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "last_accessed_at": row["last_accessed_at"],
            "access_count": int(row["access_count"]),
            "valid_from": row["valid_from"],
            "valid_to": row["valid_to"],
            "superseded_by": row["superseded_by"],
            "active": bool(row["active"]),
        }

    @staticmethod
    def _row_to_episode(row: Any) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "session_id": row["session_id"],
            "title": row["title"],
            "summary": row["summary"],
            "topics": json.loads(row["topics"] or "[]"),
            "project_id": row["project_id"],
            "message_count": int(row["message_count"]),
            "confidence": round(float(row["confidence"]), 3),
            "sources": json.loads(row["sources"] or "[]"),
            "started_at": row["started_at"],
            "ended_at": row["ended_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _index_memory(self, conn: sqlite3.Connection, memory_id: str) -> None:
        if not self._fts:
            return
        conn.execute("DELETE FROM memories_fts WHERE id = ?", (memory_id,))
        row = conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        if row and row["active"]:
            conn.execute(
                "INSERT INTO memories_fts (id, content_norm, category, tags) VALUES (?, ?, ?, ?)",
                (row["id"], row["content_norm"], normalize_text(row["category"]), " ".join(json.loads(row["tags"] or "[]"))),
            )

    def _index_episode(self, conn: sqlite3.Connection, episode_id: str) -> None:
        if not self._fts:
            return
        conn.execute("DELETE FROM episodes_fts WHERE id = ?", (episode_id,))
        row = conn.execute("SELECT * FROM episodes WHERE id = ?", (episode_id,)).fetchone()
        if row:
            conn.execute(
                "INSERT INTO episodes_fts (id, title, summary, topics) VALUES (?, ?, ?, ?)",
                (
                    row["id"],
                    normalize_text(row["title"]),
                    normalize_text(row["summary"]),
                    " ".join(normalize_text(t) for t in json.loads(row["topics"] or "[]")),
                ),
            )

    # ------------------------------------------------------------------
    # Semantic memory writes
    # ------------------------------------------------------------------
    def remember(
        self,
        content: str,
        *,
        scope: str = "global",
        project_id: str = "",
        session_id: str = "",
        category: str = "fact",
        key: str = "",
        tags: Any = None,
        source: str = "manual",
        confidence: float = 0.8,
        importance: float = 0.6,
        supersedes: str = "",
    ) -> Dict[str, Any]:
        txt = " ".join(str(content or "").split()).strip()
        if not txt:
            raise ValueError("Memory content cannot be empty.")
        txt = txt[:2000]
        norm = normalize_text(txt)
        clean_scope = (scope or "global").strip().lower()[:30] or "global"
        clean_proj = str(project_id or "").strip()[:120]
        clean_cat = (category or "fact").strip().lower()[:40] or "fact"
        clean_key = normalize_text(key)[:160] if key else ""
        clean_tags = _parse_tags(tags)
        clean_source = (source or "manual").strip()[:60] or "manual"
        conf = round(max(0.0, min(1.0, float(confidence))), 3)
        imp = round(max(0.0, min(1.0, float(importance))), 3)
        now = _now_iso()

        with self._lock:
            with managed_connection(self._connect()) as conn:
                rows = conn.execute(
                    "SELECT * FROM memories WHERE active = 1 AND scope = ? AND project_id = ?",
                    (clean_scope, clean_proj),
                ).fetchall()

                # 1) Exact duplicate reinforces the existing active memory.
                for row in rows:
                    if row["content_norm"] == norm and row["category"] == clean_cat:
                        new_conf = round(min(1.0, float(row["confidence"]) + 0.03), 3)
                        conn.execute(
                            "UPDATE memories SET hits = hits + 1, confidence = ?, updated_at = ?, last_accessed_at = ? WHERE id = ?",
                            (new_conf, now, now, row["id"]),
                        )
                        conn.commit()
                        fresh = conn.execute("SELECT * FROM memories WHERE id = ?", (row["id"],)).fetchone()
                        return {
                            "status": "exists",
                            "reinforced": True,
                            "scope": clean_scope,
                            "memory": self._row_to_memory(fresh),
                            "superseded": [],
                        }

                # 2) Conflict detection: same key (any category) or similar text in same category.
                conflicts: List[Any] = []
                for row in rows:
                    if supersedes and row["id"] == supersedes:
                        conflicts.append(row)
                        continue
                    if clean_key and row["mem_key"] and row["mem_key"] == clean_key:
                        conflicts.append(row)
                        continue
                    if row["category"] == clean_cat and contradicts(txt, row["content"], clean_cat):
                        conflicts.append(row)

                from uuid import uuid4

                new_id = uuid4().hex[:12]
                conn.execute(
                    """
                    INSERT INTO memories (
                        id, scope, project_id, session_id, category, mem_key, content,
                        content_norm, tags, source, confidence, importance, hits,
                        created_at, updated_at, last_accessed_at, access_count,
                        valid_from, valid_to, superseded_by, active
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, '', 0, ?, '', '', 1)
                    """,
                    (
                        new_id, clean_scope, clean_proj, str(session_id or ""), clean_cat,
                        clean_key, txt, norm, json.dumps(clean_tags, ensure_ascii=False),
                        clean_source, conf, imp, now, now, now,
                    ),
                )
                superseded: List[Dict[str, Any]] = []
                for row in conflicts:
                    conn.execute(
                        "UPDATE memories SET active = 0, valid_to = ?, superseded_by = ?, updated_at = ? WHERE id = ?",
                        (now, new_id, now, row["id"]),
                    )
                    if self._fts:
                        conn.execute("DELETE FROM memories_fts WHERE id = ?", (row["id"],))
                    superseded.append({
                        "id": row["id"],
                        "content": row["content"],
                        "category": row["category"],
                        "superseded_by": new_id,
                        "valid_to": now,
                    })
                self._index_memory(conn, new_id)
                conn.commit()
                fresh = conn.execute("SELECT * FROM memories WHERE id = ?", (new_id,)).fetchone()
                return {
                    "status": "updated" if superseded else "added",
                    "reinforced": False,
                    "scope": clean_scope,
                    "memory": self._row_to_memory(fresh),
                    "superseded": superseded,
                    "conflict_resolved": bool(superseded),
                }

    def patch(
        self,
        memory_id: str,
        *,
        content: Optional[str] = None,
        category: Optional[str] = None,
        tags: Any = None,
        confidence: Optional[float] = None,
        importance: Optional[float] = None,
    ) -> Dict[str, Any]:
        mid = str(memory_id or "").strip()
        if not mid:
            return {"error": "memory_id is required."}
        now = _now_iso()
        with self._lock:
            with managed_connection(self._connect()) as conn:
                row = conn.execute("SELECT * FROM memories WHERE id = ?", (mid,)).fetchone()
                if not row:
                    return {"error": f"Memory '{mid}' not found."}
                updates: List[str] = ["updated_at = ?"]
                vals: List[Any] = [now]
                if content is not None:
                    txt = " ".join(str(content).split()).strip()[:2000]
                    if not txt:
                        return {"error": "Memory content cannot be empty."}
                    updates += ["content = ?", "content_norm = ?"]
                    vals += [txt, normalize_text(txt)]
                if category is not None:
                    updates.append("category = ?")
                    vals.append((category or "fact").strip().lower()[:40] or "fact")
                if tags is not None:
                    updates.append("tags = ?")
                    vals.append(json.dumps(_parse_tags(tags), ensure_ascii=False))
                if confidence is not None:
                    updates.append("confidence = ?")
                    vals.append(round(max(0.0, min(1.0, float(confidence))), 3))
                if importance is not None:
                    updates.append("importance = ?")
                    vals.append(round(max(0.0, min(1.0, float(importance))), 3))
                vals.append(mid)
                conn.execute(f"UPDATE memories SET {', '.join(updates)} WHERE id = ?", vals)
                self._index_memory(conn, mid)
                conn.commit()
                fresh = conn.execute("SELECT * FROM memories WHERE id = ?", (mid,)).fetchone()
                return {"status": "patched", "memory": self._row_to_memory(fresh)}

    def forget(
        self,
        memory_id: str = "",
        *,
        key: str = "",
        content: str = "",
        scope: str = "",
        project_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        now = _now_iso()
        mid = str(memory_id or "").strip()
        clean_key = normalize_text(key) if key else ""
        clean_norm = normalize_text(content) if content else ""
        with self._lock:
            with managed_connection(self._connect()) as conn:
                if mid:
                    rows = conn.execute("SELECT id, content FROM memories WHERE id = ? AND active = 1", (mid,)).fetchall()
                else:
                    clauses = ["active = 1"]
                    vals: List[Any] = []
                    if clean_key:
                        clauses.append("mem_key = ?")
                        vals.append(clean_key)
                    if clean_norm:
                        clauses.append("content_norm = ?")
                        vals.append(clean_norm)
                    if scope:
                        clauses.append("scope = ?")
                        vals.append(scope.strip().lower())
                    if project_id is not None:
                        clauses.append("project_id = ?")
                        vals.append(str(project_id).strip())
                    if len(clauses) == 1:
                        return {"error": "Provide memory_id, key or content to forget."}
                    rows = conn.execute(
                        f"SELECT id, content FROM memories WHERE {' AND '.join(clauses)}", vals
                    ).fetchall()
                if not rows:
                    return {"status": "not_found", "forgotten": 0, "ids": []}
                ids = [r["id"] for r in rows]
                for rid in ids:
                    conn.execute(
                        "UPDATE memories SET active = 0, valid_to = ?, updated_at = ? WHERE id = ?",
                        (now, now, rid),
                    )
                    if self._fts:
                        conn.execute("DELETE FROM memories_fts WHERE id = ?", (rid,))
                conn.commit()
                return {
                    "status": "forgotten",
                    "forgotten": len(ids),
                    "ids": ids,
                    "contents": [r["content"] for r in rows],
                }

    # ------------------------------------------------------------------
    # Semantic memory reads
    # ------------------------------------------------------------------
    @staticmethod
    def _recency_boost(updated_at: str) -> float:
        try:
            dt = datetime.fromisoformat(updated_at)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            days = max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0)
            return 0.3 * (0.5 ** (days / 30.0))
        except Exception:
            return 0.0

    def _rank(self, row: Any, fts_score: float = 0.0) -> float:
        return round(
            fts_score
            + 0.6 * float(row["confidence"])
            + 0.4 * float(row["importance"])
            + self._recency_boost(row["updated_at"]),
            4,
        )

    def search(
        self,
        query: str = "",
        *,
        scope: str = "",
        project_id: Optional[str] = None,
        category: str = "",
        tags: Any = None,
        since: Any = "",
        until: Any = "",
        include_inactive: bool = False,
        limit: int = 8,
        touch: bool = False,
    ) -> List[Dict[str, Any]]:
        q = (query or "").strip()
        lim = max(1, min(50, int(limit or 8)))
        since_iso = to_utc_iso(since)
        until_iso = to_utc_iso(until, end_of_day=True)
        clean_scope = (scope or "").strip().lower()
        clean_cat = (category or "").strip().lower()
        wanted_tags = set(_parse_tags(tags))

        def matches(row: Any) -> bool:
            if not include_inactive and not int(row["active"]):
                return False
            if clean_scope and row["scope"] != clean_scope:
                return False
            if project_id is not None and row["project_id"] != str(project_id or "").strip():
                return False
            if clean_cat and row["category"] != clean_cat:
                return False
            if wanted_tags:
                row_tags = set(json.loads(row["tags"] or "[]"))
                if not (wanted_tags & row_tags):
                    return False
            if since_iso and (row["updated_at"] or "") < since_iso:
                return False
            if until_iso and (row["updated_at"] or "") > until_iso:
                return False
            return True

        fts_scores: Dict[str, float] = {}
        rows_by_id: Dict[str, Any] = {}
        with self._lock:
            with managed_connection(self._connect()) as conn:
                if q:
                    fts_terms = _fts_query(q)
                    if self._fts and fts_terms:
                        try:
                            fts_rows = conn.execute(
                                "SELECT id, bm25(memories_fts) AS score FROM memories_fts WHERE memories_fts MATCH ? LIMIT 60",
                                (fts_terms,),
                            ).fetchall()
                            for fr in fts_rows:
                                fts_scores[fr["id"]] = round(-float(fr["score"] or 0.0), 4)
                        except sqlite3.OperationalError:
                            fts_scores = {}
                    like = f"%{normalize_text(q)}%"
                    candidates = conn.execute(
                        "SELECT * FROM memories WHERE content_norm LIKE ? LIMIT 120", (like,)
                    ).fetchall()
                    # Token-overlap fallback for queries whose tokens are reordered or partial.
                    if len(candidates) < 8:
                        q_tokens = content_tokens(q, drop_stopwords=True)
                        for row in conn.execute("SELECT * FROM memories LIMIT 500").fetchall():
                            if row["id"] in rows_by_id:
                                continue
                            if q_tokens and _token_matches(q_tokens, content_tokens(row["content_norm"], drop_stopwords=True)):
                                candidates.append(row)
                    for row in candidates:
                        if row["id"] not in rows_by_id:
                            rows_by_id[row["id"]] = row
                    for fid in fts_scores:
                        if fid in rows_by_id:
                            continue
                        row = conn.execute("SELECT * FROM memories WHERE id = ?", (fid,)).fetchone()
                        if row:
                            rows_by_id[fid] = row
                else:
                    for row in conn.execute("SELECT * FROM memories ORDER BY updated_at DESC LIMIT 200").fetchall():
                        rows_by_id[row["id"]] = row

                ranked: List[tuple[float, Any]] = []
                for row in rows_by_id.values():
                    if not matches(row):
                        continue
                    ranked.append((self._rank(row, fts_scores.get(row["id"], 0.0)), row))
                # Highest relevance first; for equal scores prefer newer records.
                top = sorted(
                    ((score, row) for score, row in ranked),
                    key=lambda item: (item[0], item[1]["updated_at"]),
                    reverse=True,
                )[:lim]
                out: List[Dict[str, Any]] = []
                now = _now_iso()
                for score, row in top:
                    item = self._row_to_memory(row)
                    item["score"] = score
                    out.append(item)
                if touch and out:
                    for item in out:
                        conn.execute(
                            "UPDATE memories SET last_accessed_at = ?, access_count = access_count + 1 WHERE id = ?",
                            (now, item["id"]),
                        )
                    conn.commit()
                return out

    def get(self, memory_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with managed_connection(self._connect()) as conn:
                row = conn.execute("SELECT * FROM memories WHERE id = ?", (str(memory_id or "").strip(),)).fetchone()
                return self._row_to_memory(row) if row else None

    def history(self, memory_id: str) -> Dict[str, Any]:
        """Returns the conflict chain for a memory (what it replaced / what replaced it)."""
        with self._lock:
            with managed_connection(self._connect()) as conn:
                row = conn.execute("SELECT * FROM memories WHERE id = ?", (str(memory_id or "").strip(),)).fetchone()
                if not row:
                    return {"error": f"Memory '{memory_id}' not found."}
                replaced = conn.execute("SELECT * FROM memories WHERE superseded_by = ?", (row["id"],)).fetchall()
                replaced_by = None
                if row["superseded_by"]:
                    replaced_by = conn.execute("SELECT * FROM memories WHERE id = ?", (row["superseded_by"],)).fetchone()
                return {
                    "memory": self._row_to_memory(row),
                    "superseded": [self._row_to_memory(r) for r in replaced],
                    "superseded_by": self._row_to_memory(replaced_by) if replaced_by else None,
                }

    def format_for_prompt(
        self,
        query: str,
        *,
        project_id: str = "",
        max_chars: int = 1100,
        limit: int = 6,
    ) -> str:
        candidates: List[Dict[str, Any]] = []
        seen: set[str] = set()
        scopes = [("global", ""), ("user", "")]
        if project_id:
            scopes.append(("project", project_id))
        for scope, proj in scopes:
            try:
                hits = self.search(query, scope=scope, project_id=proj, limit=limit)
            except Exception:
                hits = []
            for h in hits:
                if h["id"] in seen:
                    continue
                seen.add(h["id"])
                candidates.append(h)
        # Core identity facts (e.g. the user's name) must stay visible even when
        # the query wording differs from the stored phrasing (اسمي vs اسم المستخدم).
        for scope in ("user", "global"):
            try:
                identity_hits = self.search("", scope=scope, project_id="", category="identity", limit=2)
            except Exception:
                identity_hits = []
            for h in identity_hits:
                if h["id"] in seen:
                    continue
                seen.add(h["id"])
                candidates.append(h)
        if not candidates:
            return ""
        candidates.sort(key=lambda h: (-float(h.get("score", 0.0)), h.get("updated_at", "")))
        lines: List[str] = ["<long_term_memory>"]
        used = 0
        for h in candidates[:limit]:
            date = str(h.get("updated_at") or "")[:10]
            idx = h.get("id", "")[:4]
            line = (
                f"- [{h.get('category', 'fact')}|ثقة={h.get('confidence', 0.0):.2f}|"
                f"مصدر={h.get('source', 'manual')}|{date}|#{idx}] {h.get('content', '')}"
            )
            if used + len(line) > max_chars:
                break
            lines.append(line)
            used += len(line)
        if len(lines) == 1:
            return ""
        lines.append("</long_term_memory>")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Episodic memory
    # ------------------------------------------------------------------
    def save_episode(
        self,
        session_id: str,
        title: str,
        summary: str,
        *,
        topics: Any = None,
        project_id: str = "",
        message_count: int = 0,
        confidence: float = 0.6,
        sources: Any = None,
        started_at: str = "",
        ended_at: str = "",
    ) -> Dict[str, Any]:
        sid = str(session_id or "").strip()
        if not sid:
            raise ValueError("session_id is required.")
        now = _now_iso()
        topic_list = _parse_tags(topics) or [str(t).strip() for t in (topics or []) if str(t).strip()][:8]
        source_list = sources if isinstance(sources, list) else []
        conf = round(max(0.0, min(1.0, float(confidence))), 3)
        clean_title = " ".join(str(title or "").split()).strip()[:160] or "جلسة"
        clean_summary = str(summary or "").strip()[:1200]
        with self._lock:
            with managed_connection(self._connect()) as conn:
                existing = conn.execute("SELECT id FROM episodes WHERE session_id = ?", (sid,)).fetchone()
                if existing:
                    eid = existing["id"]
                    conn.execute(
                        """
                        UPDATE episodes SET title = ?, summary = ?, topics = ?, project_id = ?,
                            message_count = ?, confidence = ?, sources = ?, started_at = ?, ended_at = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            clean_title, clean_summary, json.dumps(topic_list, ensure_ascii=False),
                            str(project_id or ""), int(message_count), conf,
                            json.dumps(source_list, ensure_ascii=False),
                            to_utc_iso(started_at) or now, to_utc_iso(ended_at) or now, now, eid,
                        ),
                    )
                else:
                    from uuid import uuid4

                    eid = uuid4().hex[:12]
                    conn.execute(
                        """
                        INSERT INTO episodes (
                            id, session_id, title, summary, topics, project_id,
                            message_count, confidence, sources, started_at, ended_at,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            eid, sid, clean_title, clean_summary, json.dumps(topic_list, ensure_ascii=False),
                            str(project_id or ""), int(message_count), conf,
                            json.dumps(source_list, ensure_ascii=False),
                            to_utc_iso(started_at) or now, to_utc_iso(ended_at) or now, now, now,
                        ),
                    )
                self._index_episode(conn, eid)
                conn.commit()
                row = conn.execute("SELECT * FROM episodes WHERE id = ?", (eid,)).fetchone()
                return self._row_to_episode(row)

    def get_episode(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with managed_connection(self._connect()) as conn:
                row = conn.execute("SELECT * FROM episodes WHERE session_id = ?", (str(session_id or "").strip(),)).fetchone()
                return self._row_to_episode(row) if row else None

    def search_episodes(
        self,
        query: str = "",
        *,
        since: Any = "",
        until: Any = "",
        project_id: Optional[str] = None,
        session_id: str = "",
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        q = (query or "").strip()
        lim = max(1, min(50, int(limit or 10)))
        since_iso = to_utc_iso(since)
        until_iso = to_utc_iso(until, end_of_day=True)
        clean_sid = (session_id or "").strip()

        def matches(row: Any) -> bool:
            if clean_sid and row["session_id"] != clean_sid:
                return False
            if project_id is not None and row["project_id"] != str(project_id or "").strip():
                return False
            # Overlap test: episode ended before range start, or starts after range end.
            if since_iso and (row["ended_at"] or "") and row["ended_at"] < since_iso:
                return False
            if until_iso and (row["started_at"] or "") and row["started_at"] > until_iso:
                return False
            return True

        with self._lock:
            with managed_connection(self._connect()) as conn:
                scores: Dict[str, float] = {}
                if q:
                    fts_terms = _fts_query(q)
                    if self._fts and fts_terms:
                        try:
                            for fr in conn.execute(
                                "SELECT id, bm25(episodes_fts) AS score FROM episodes_fts WHERE episodes_fts MATCH ? LIMIT 60",
                                (fts_terms,),
                            ).fetchall():
                                scores[fr["id"]] = round(-float(fr["score"] or 0.0), 4)
                        except sqlite3.OperationalError:
                            scores = {}
                    like = f"%{normalize_text(q)}%"
                    for row in conn.execute(
                        "SELECT * FROM episodes WHERE lower(title) LIKE ? OR lower(summary) LIKE ? OR lower(topics) LIKE ? LIMIT 100",
                        (f"%{q.lower()}%", f"%{q.lower()}%", f"%{q.lower()}%"),
                    ).fetchall():
                        scores.setdefault(row["id"], 0.5)
                    if not scores:
                        for row in conn.execute("SELECT * FROM episodes LIMIT 100").fetchall():
                            hay = normalize_text(f"{row['title']} {row['summary']} {row['topics']}")
                            if like.strip("%") and like.strip("%") in hay:
                                scores[row["id"]] = 0.4
                    # Token-overlap fallback so reordered / partial queries still match.
                    q_tokens = content_tokens(q, drop_stopwords=True)
                    if q_tokens:
                        for row in conn.execute("SELECT * FROM episodes LIMIT 300").fetchall():
                            if row["id"] in scores:
                                continue
                            row_tokens = content_tokens(
                                f"{row['title']} {row['summary']} {row['topics']}", drop_stopwords=True
                            )
                            overlap = len(q_tokens & row_tokens)
                            if overlap or _token_matches(q_tokens, row_tokens):
                                scores[row["id"]] = 0.1 + 0.05 * min(max(overlap, 1), 8)
                all_rows = conn.execute("SELECT * FROM episodes ORDER BY updated_at DESC LIMIT 300").fetchall()
                out: List[tuple[float, Dict[str, Any]]] = []
                for row in all_rows:
                    if not matches(row):
                        continue
                    if q and scores:
                        if row["id"] not in scores:
                            continue
                        rank = scores[row["id"]] + 0.4 * float(row["confidence"])
                    elif q:
                        continue
                    else:
                        rank = 0.4 * float(row["confidence"]) + self._recency_boost(row["updated_at"])
                    item = self._row_to_episode(row)
                    item["score"] = round(rank, 4)
                    out.append((rank, item))
                out.sort(key=lambda pair: (pair[0], pair[1]["ended_at"]), reverse=True)
                return [item for _, item in out[:lim]]

    def list_episodes(self, *, project_id: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
        return self.search_episodes(query="", project_id=project_id, limit=limit)

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            with managed_connection(self._connect()) as conn:
                total = conn.execute("SELECT COUNT(*) AS c FROM memories").fetchone()["c"]
                active = conn.execute("SELECT COUNT(*) AS c FROM memories WHERE active = 1").fetchone()["c"]
                superseded = conn.execute("SELECT COUNT(*) AS c FROM memories WHERE superseded_by != ''").fetchone()["c"]
                episodes = conn.execute("SELECT COUNT(*) AS c FROM episodes").fetchone()["c"]
                by_scope = {
                    row["scope"]: row["c"]
                    for row in conn.execute("SELECT scope, COUNT(*) AS c FROM memories WHERE active = 1 GROUP BY scope").fetchall()
                }
        return {
            "db_path": str(self.db_path),
            "fts5": self._fts,
            "memories_total": int(total),
            "memories_active": int(active),
            "memories_superseded": int(superseded),
            "episodes": int(episodes),
            "active_by_scope": by_scope,
        }


# ----------------------------------------------------------------------
# Extractive session summarization (deterministic, no LLM required)
# ----------------------------------------------------------------------
def _keywords(texts: List[str], limit: int = 6) -> List[str]:
    counts: Dict[str, int] = {}
    display: Dict[str, str] = {}
    for txt in texts:
        for tok in _TOKEN_RE.findall(str(txt or "")):
            low = tok.lower()
            if len(low) < 3 or low in _STOPWORDS or low.isdigit():
                continue
            norm = normalize_text(low)
            if norm in _STOPWORDS:
                continue
            counts[norm] = counts.get(norm, 0) + 1
            display.setdefault(norm, tok)
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [display[n] for n, c in ranked[:limit] if c >= 1]


def summarize_messages(
    messages: List[Dict[str, Any]],
    *,
    session_id: str = "",
    title: str = "",
    project_id: str = "",
    max_chars: int = 800,
) -> Dict[str, Any]:
    """Builds a structured episode summary with confidence and traceable sources."""
    clean = [
        m for m in messages
        if isinstance(m, dict) and str(m.get("content") or "").strip()
    ]
    if not clean:
        now = _now_iso()
        return {
            "session_id": session_id,
            "title": title or "جلسة فارغة",
            "summary": "",
            "topics": [],
            "project_id": project_id,
            "message_count": 0,
            "confidence": 0.0,
            "sources": [],
            "started_at": now,
            "ended_at": now,
        }

    user_msgs = [(i, m) for i, m in enumerate(clean) if m.get("role") == "user"]
    assistant_msgs = [(i, m) for i, m in enumerate(clean) if m.get("role") == "assistant"]

    def clip(text: Any, n: int) -> str:
        t = " ".join(str(text or "").split()).strip()
        return t if len(t) <= n else t[: n - 1].rstrip() + "…"

    requests: List[str] = []
    for _, m in user_msgs:
        piece = clip(m.get("content"), 160)
        if piece and piece not in requests:
            requests.append(piece)
        if len(requests) >= 3:
            break
    outcomes: List[str] = []
    for _, m in reversed(assistant_msgs):
        piece = clip(m.get("content"), 220)
        if piece:
            outcomes.append(piece)
            break
    topics = _keywords([str(m.get("content") or "") for m in clean], limit=6)
    topic_line = (" · " + "، ".join(topics[:4])) if topics else ""
    summary_parts = []
    if requests:
        summary_parts.append("طلبات المستخدم: " + "؛ ".join(requests))
    if outcomes:
        summary_parts.append("النتيجة الأخيرة: " + outcomes[0])
    summary = "\n".join(summary_parts)[:max_chars].strip()
    if len(summary) >= max_chars:
        summary = summary[: max_chars - 1].rstrip() + "…"
    if topic_line and len(summary) + len(topic_line) <= max_chars:
        summary = (summary + "\nالمواضيع:" + topic_line).strip()

    # Sources: first user request(s), final assistant outcome and first/last message.
    source_indices: List[int] = []
    if user_msgs:
        source_indices.append(user_msgs[0][0])
        if len(user_msgs) > 1:
            source_indices.append(user_msgs[-1][0])
    if assistant_msgs:
        source_indices.append(assistant_msgs[-1][0])
    source_indices.append(len(clean) - 1)
    sources: List[Dict[str, Any]] = []
    for idx in dict.fromkeys(source_indices):
        m = clean[idx]
        sources.append({
            "index": idx,
            "role": m.get("role", ""),
            "timestamp": m.get("timestamp", ""),
            "excerpt": clip(m.get("content"), 120),
        })

    total_msgs = len(clean)
    confidence = (
        0.25
        + min(0.30, total_msgs * 0.02)
        + (0.15 if requests else 0.0)
        + (0.20 if outcomes else 0.0)
        + (0.10 if len(topics) >= 2 else 0.0)
    )
    confidence = round(min(0.95, confidence), 3)
    started = str(clean[0].get("timestamp") or "") or _now_iso()
    ended = str(clean[-1].get("timestamp") or "") or _now_iso()
    if not title:
        title = clip(requests[0] if requests else topics[0] if topics else "جلسة", 120)
    return {
        "session_id": session_id,
        "title": title[:160],
        "summary": summary,
        "topics": topics,
        "project_id": project_id,
        "message_count": total_msgs,
        "confidence": confidence,
        "sources": sources,
        "started_at": to_utc_iso(started) or started,
        "ended_at": to_utc_iso(ended) or ended,
    }


def auto_summarize_session(
    session_store: Any,
    memory_store: LongTermMemoryStore,
    session_id: str,
    *,
    min_messages: int = 6,
    project_id: str = "",
    force: bool = False,
    max_chars: int = 800,
) -> Dict[str, Any]:
    """Summarizes a session into episodic memory once it reaches ``min_messages``."""
    if not session_id:
        return {"skipped": True, "reason": "missing_session_id"}
    messages = session_store.get_session_messages(session_id)
    existing = memory_store.get_episode(session_id)
    if len(messages) < max(1, int(min_messages)) and not force:
        return {"skipped": True, "reason": "session_too_short", "message_count": len(messages)}
    if existing and int(existing.get("message_count", 0)) == len(messages) and not force:
        return {"skipped": True, "reason": "up_to_date", "episode": existing}
    meta = {}
    try:
        meta = session_store.get_session_meta(session_id)
    except Exception:
        meta = {}
    summary = summarize_messages(
        messages,
        session_id=session_id,
        title=str(meta.get("title") or "") if str(meta.get("title_source") or "") == "user" else "",
        project_id=project_id or str(meta.get("project_name") or ""),
        max_chars=max_chars,
    )
    episode = memory_store.save_episode(
        session_id=session_id,
        title=summary["title"],
        summary=summary["summary"],
        topics=summary["topics"],
        project_id=summary["project_id"],
        message_count=summary["message_count"],
        confidence=summary["confidence"],
        sources=summary["sources"],
        started_at=summary["started_at"],
        ended_at=summary["ended_at"],
    )
    return {"skipped": False, "episode": episode}


# ----------------------------------------------------------------------
# Heuristic extraction of durable user facts from a turn (no LLM needed)
# ----------------------------------------------------------------------
_EXPLICIT_REMEMBER_RE = re.compile(
    r"(?:^|[\s،,.;؛:\n])و?(?:من\s+فضلك\s+|please\s+)?"
    r"(?:تذكر|احفظ|سجل|remember(?:\s+that)?|note\s+that)"
    r"\s*[:\-]?\s*(?:أن|ان|بأن|بان)?\s*(.{3,240})",
    re.IGNORECASE,
)
_NAME_RE = re.compile(
    r"(?:أنا\s+اسمي|انا\s+اسمي|اسمي|اسمى|my\s+name\s+is|call\s+me|i\s+am\s+called|i(?:'| a)?m\s+called)\s+"
    r"([^\n،,.;؟?!]{2,60})",
    re.IGNORECASE,
)
_PREFERENCE_RE = re.compile(
    r"(?:^|[\s،,.;؛:\n])و?("
    r"(?:أفضل|أفضّل|أحب|أكره|أفضل\s+أن|أحب\s+أن|"
    r"i\s+prefer|i\s+like|i\s+love|i\s+hate|i\s+dislike|i\s+don'?t\s+like|i\s+do\s+not\s+like)\s+"
    r"[^\n.!؟?؛;]{2,160})",
    re.IGNORECASE,
)
_NEG_INSTRUCTION_RE = re.compile(
    r"(?:^|[\s،,.;؛:\n])و?("
    r"(?:لا\s+تستخدم|لا\s+تستعمل|لا\s+أريد|لا\s+اريد|تجنب|ممنوع\s+استخدام|"
    r"never\s+use|do\s+not\s+use|don'?t\s+use|avoid)\s+"
    r"[^\n.!؟?؛;]{2,160})",
    re.IGNORECASE,
)
_POS_INSTRUCTION_RE = re.compile(
    r"(?:^|[\s،,.;؛:\n])و?("
    r"(?:(?:دائماً|دائما|دائمًا|دايماً|دايما)\s+استخدم|استخدم\s+(?:دائماً|دائما|دائمًا|دايماً|دايما)|always\s+use)"
    r"\s+[^\n.!؟?؛;]{2,160})",
    re.IGNORECASE,
)


def _clean_fact_text(text: str, max_chars: int = 240) -> str:
    t = " ".join(str(text or "").split()).strip(" :،,.-")
    # Cut chained clauses like "اسمي أحمد وأحب القهوة" at the conjunction.
    t = re.split(
        r"\s+(?:و(?:أحب|احب|أفضل|افضل|أكره|اكره|أعمل|اعمل|أسكن|اسكن|أدرس|ادرس)|and\s+i\s+(?:like|prefer|love|hate|live|work))\b",
        t,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip(" :،,.-")
    if len(t) > max_chars:
        t = t[: max_chars - 1].rstrip() + "…"
    return t


def extract_durable_facts(user_input: str) -> List[Dict[str, Any]]:
    """Extracts explicit and heuristic durable facts/preferences from a user turn.

    Conservative by design: questions and very short fragments are ignored, and
    every fact carries its provenance (``explicit_user`` vs ``auto_distill``) so
    later conflict resolution can prefer explicit statements.
    """
    raw = (user_input or "").strip()
    if len(raw) < 4:
        return []
    is_question = raw.endswith(("?", "؟"))
    text = raw[:1500]
    facts: List[Dict[str, Any]] = []
    seen: set[str] = set()

    def add(content: str, category: str, *, key: str = "", source: str = "auto_distill",
            confidence: float = 0.65, importance: float = 0.65, tags: Optional[List[str]] = None) -> None:
        clean = _clean_fact_text(content)
        if len(clean) < 2:
            return
        norm = normalize_text(clean)
        if not norm or norm in seen:
            return
        seen.add(norm)
        facts.append({
            "content": clean,
            "category": category,
            "key": key,
            "scope": "user",
            "source": source,
            "confidence": confidence,
            "importance": importance,
            "tags": tags or [],
        })

    # 1) Explicit "remember that ..." requests (even in long messages).
    if not re.search(r"(?:هل\s+تتذكر|do\s+you\s+remember)", raw, re.IGNORECASE):
        for match in _EXPLICIT_REMEMBER_RE.finditer(text):
            clause = match.group(1)
            # Stop at the end of the current sentence.
            clause = re.split(r"[\n.!؟?](?:\s|$)", clause, maxsplit=1)[0]
            add(clause, "fact", source="explicit_user", confidence=0.88, importance=0.82, tags=["explicit"])

    # 2) Auto patterns skip direct questions.
    if not is_question:
        name_match = _NAME_RE.search(text)
        if name_match:
            name = _clean_fact_text(name_match.group(1), max_chars=60)
            if name and len(name) >= 2:
                add(f"اسم المستخدم: {name}", "identity", key="user_name",
                    source="auto_distill", confidence=0.88, importance=0.85, tags=["profile"])
        for match in _PREFERENCE_RE.finditer(text):
            add(match.group(1), "preference", confidence=0.65, importance=0.6, tags=["preference"])
        for match in _NEG_INSTRUCTION_RE.finditer(text):
            add(match.group(1), "instruction", confidence=0.72, importance=0.72, tags=["instruction"])
        for match in _POS_INSTRUCTION_RE.finditer(text):
            add(match.group(1), "instruction",
                confidence=0.72, importance=0.72, tags=["instruction"])

    return facts
