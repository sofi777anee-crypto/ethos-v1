"""Persistent SQLite Tool Cache & Semantic Q&A Cache (00.40.0 v)."""

import hashlib
import json
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from .tool_cache import CrossSessionToolCache
from .db import managed_connection


class PersistentToolCache:
    """SQLite-backed cross-restart cache for read-only web/media tool outputs."""

    def __init__(self, db_path: Path, default_ttl: float = 1800.0, max_rows: int = 2000) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.default_ttl = max(10.0, float(default_ttl))
        self.max_rows = max(50, int(max_rows))
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock, managed_connection(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tool_cache (
                    cache_key TEXT PRIMARY KEY,
                    tool_name TEXT NOT NULL,
                    value TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tool_cache_exp ON tool_cache(expires_at)")

    def get(self, tool_name: str, arguments: Dict[str, Any], now_ts: Optional[float] = None) -> Optional[str]:
        if not CrossSessionToolCache.is_cacheable(tool_name):
            return None
        key = CrossSessionToolCache.make_key(tool_name, arguments)
        now = now_ts if now_ts is not None else time.time()
        with self._lock, managed_connection(self._connect()) as conn:
            row = conn.execute(
                "SELECT value, expires_at FROM tool_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
            if not row:
                return None
            val, exp = row
            if now >= float(exp):
                conn.execute("DELETE FROM tool_cache WHERE cache_key = ?", (key,))
                return None
            conn.execute("UPDATE tool_cache SET updated_at = ? WHERE cache_key = ?", (now, key))
            return str(val)

    def invalidate(self, *, tool_name: str = "", all_: bool = False) -> int:
        with self._lock, managed_connection(self._connect()) as conn:
            if all_:
                cur = conn.execute("DELETE FROM tool_cache")
            elif tool_name:
                cur = conn.execute("DELETE FROM tool_cache WHERE tool_name = ?", (tool_name,))
            else:
                return 0
            return int(cur.rowcount or 0)

    def cleanup_expired(self, now_ts: Optional[float] = None) -> int:
        now = now_ts if now_ts is not None else time.time()
        with self._lock, managed_connection(self._connect()) as conn:
            cur = conn.execute("DELETE FROM tool_cache WHERE expires_at <= ?", (now,))
            return int(cur.rowcount or 0)

    def stats(self) -> Dict[str, Any]:
        with self._lock, managed_connection(self._connect()) as conn:
            total = conn.execute("SELECT COUNT(*) FROM tool_cache").fetchone()[0]
            by_tool = {
                row["tool_name"]: row["c"]
                for row in conn.execute("SELECT tool_name, COUNT(*) AS c FROM tool_cache GROUP BY tool_name").fetchall()
            }
        return {"entries": int(total), "by_tool": by_tool}

    def put(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        value: str,
        ttl: Optional[float] = None,
        now_ts: Optional[float] = None,
    ) -> None:
        if not CrossSessionToolCache.is_cacheable(tool_name) or not value or '"error"' in value[:60]:
            return
        key = CrossSessionToolCache.make_key(tool_name, arguments)
        now = now_ts if now_ts is not None else time.time()
        exp = now + (float(ttl) if ttl is not None else self.default_ttl)
        with self._lock, managed_connection(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO tool_cache(cache_key, tool_name, value, expires_at, updated_at)
                VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    value = excluded.value,
                    expires_at = excluded.expires_at,
                    updated_at = excluded.updated_at
                """,
                (key, tool_name, value, exp, now),
            )
            count = conn.execute("SELECT COUNT(*) FROM tool_cache").fetchone()[0]
            if count > self.max_rows:
                overflow = count - self.max_rows
                conn.execute(
                    """
                    DELETE FROM tool_cache WHERE cache_key IN (
                        SELECT cache_key FROM tool_cache ORDER BY updated_at ASC LIMIT ?
                    )
                    """,
                    (overflow,),
                )


def _normalize_text(text: str) -> str:
    cleaned = re.sub(r"[^\w\s\u0600-\u06FF]", " ", (text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _semantic_features(text: str) -> Set[str]:
    norm = _normalize_text(text)
    if not norm:
        return set()
    tokens = norm.split()
    feats: Set[str] = set(tokens)
    compact = norm.replace(" ", "")
    for i in range(max(0, len(compact) - 2)):
        feats.add("g:" + compact[i : i + 3])
    return feats


def _jaccard_similarity(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


class SemanticQueryCache:
    """Lightweight SQLite-backed semantic similarity cache for fast-path Q&A."""

    def __init__(
        self,
        db_path: Path,
        similarity_threshold: float = 0.86,
        default_ttl: float = 900.0,
        max_entries: int = 500,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.similarity_threshold = float(similarity_threshold)
        self.default_ttl = max(10.0, float(default_ttl))
        self.max_entries = max(32, int(max_entries))
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock, managed_connection(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS semantic_qa_cache (
                    query_hash TEXT PRIMARY KEY,
                    model TEXT NOT NULL,
                    query_text TEXT NOT NULL,
                    features_json TEXT NOT NULL,
                    response_text TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )

    def get(
        self,
        query_text: str,
        model: str = "",
        now_ts: Optional[float] = None,
    ) -> Optional[Tuple[str, float]]:
        norm = _normalize_text(query_text)
        if len(norm) < 2:
            return None
        q_feats = _semantic_features(norm)
        if not q_feats:
            return None
        q_hash = hashlib.sha256(f"{model}:{norm}".encode("utf-8")).hexdigest()
        now = now_ts if now_ts is not None else time.time()
        with self._lock, managed_connection(self._connect()) as conn:
            exact = conn.execute(
                "SELECT response_text, expires_at FROM semantic_qa_cache WHERE query_hash = ?",
                (q_hash,),
            ).fetchone()
            if exact:
                resp, exp = exact
                if now < float(exp):
                    conn.execute("UPDATE semantic_qa_cache SET updated_at = ? WHERE query_hash = ?", (now, q_hash))
                    return (str(resp), 1.0)
                conn.execute("DELETE FROM semantic_qa_cache WHERE query_hash = ?", (q_hash,))

            rows = conn.execute(
                "SELECT query_hash, features_json, response_text, expires_at FROM semantic_qa_cache WHERE model = ? AND expires_at > ? ORDER BY updated_at DESC LIMIT 120",
                (model, now),
            ).fetchall()
            best_score = 0.0
            best_resp: Optional[str] = None
            for _, fjson, resp, _ in rows:
                try:
                    r_feats = set(json.loads(fjson))
                except Exception:
                    continue
                score = _jaccard_similarity(q_feats, r_feats)
                if score > best_score:
                    best_score = score
                    best_resp = str(resp)
            if best_resp is not None and best_score >= self.similarity_threshold:
                return (best_resp, round(best_score, 4))
            return None

    def invalidate(self, *, model: str = "", all_: bool = False) -> int:
        with self._lock, managed_connection(self._connect()) as conn:
            if all_:
                cur = conn.execute("DELETE FROM semantic_qa_cache")
            elif model:
                cur = conn.execute("DELETE FROM semantic_qa_cache WHERE model = ?", (model,))
            else:
                return 0
            return int(cur.rowcount or 0)

    def stats(self) -> Dict[str, Any]:
        with self._lock, managed_connection(self._connect()) as conn:
            total = conn.execute("SELECT COUNT(*) FROM semantic_qa_cache").fetchone()[0]
            by_model = {
                row["model"]: row["c"]
                for row in conn.execute("SELECT model, COUNT(*) AS c FROM semantic_qa_cache GROUP BY model").fetchall()
            }
        return {"entries": int(total), "by_model": by_model}

    def put(
        self,
        query_text: str,
        response_text: str,
        model: str = "",
        ttl: Optional[float] = None,
        now_ts: Optional[float] = None,
    ) -> None:
        norm = _normalize_text(query_text)
        if len(norm) < 2 or not (response_text or "").strip():
            return
        q_feats = sorted(_semantic_features(norm))
        q_hash = hashlib.sha256(f"{model}:{norm}".encode("utf-8")).hexdigest()
        now = now_ts if now_ts is not None else time.time()
        exp = now + (float(ttl) if ttl is not None else self.default_ttl)
        with self._lock, managed_connection(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO semantic_qa_cache(query_hash, model, query_text, features_json, response_text, expires_at, updated_at)
                VALUES(?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(query_hash) DO UPDATE SET
                    response_text = excluded.response_text,
                    expires_at = excluded.expires_at,
                    updated_at = excluded.updated_at
                """,
                (q_hash, model, query_text[:500], json.dumps(q_feats, ensure_ascii=False), response_text, exp, now),
            )
            count = conn.execute("SELECT COUNT(*) FROM semantic_qa_cache").fetchone()[0]
            if count > self.max_entries:
                overflow = count - self.max_entries
                conn.execute(
                    """
                    DELETE FROM semantic_qa_cache WHERE query_hash IN (
                        SELECT query_hash FROM semantic_qa_cache ORDER BY updated_at ASC LIMIT ?
                    )
                    """,
                    (overflow,),
                )
