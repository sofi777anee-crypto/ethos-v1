"""SQLite FTS5 BM25 Hybrid Memory Index with Unicode61 Arabic/English Support (00.34.0 v)."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Dict, List


class FTS5MemoryIndex:
    """Fast BM25-ranked full-text search index for agent memories, sessions, and docs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._fts5_available = True
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock:
            with closing(self._connect()) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS docs_fallback (
                        doc_id TEXT PRIMARY KEY,
                        namespace TEXT NOT NULL,
                        title TEXT NOT NULL,
                        content TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                try:
                    conn.execute(
                        """
                        CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts
                        USING fts5(doc_id UNINDEXED, namespace, title, content, tokenize='unicode61')
                        """
                    )
                except sqlite3.OperationalError:
                    self._fts5_available = False
                conn.commit()

    def index_document(self, doc_id: str, namespace: str, title: str, content: str) -> None:
        did = (doc_id or "").strip()
        ns = (namespace or "default").strip()
        ttl = (title or "").strip()
        txt = (content or "").strip()
        if not did or not (ttl or txt):
            return
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with closing(self._connect()) as conn:
                conn.execute(
                    """
                    INSERT INTO docs_fallback (doc_id, namespace, title, content, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(doc_id) DO UPDATE SET
                        namespace = excluded.namespace,
                        title = excluded.title,
                        content = excluded.content,
                        updated_at = excluded.updated_at
                    """,
                    (did, ns, ttl, txt, now),
                )
                if self._fts5_available:
                    conn.execute("DELETE FROM docs_fts WHERE doc_id = ?", (did,))
                    conn.execute(
                        "INSERT INTO docs_fts (doc_id, namespace, title, content) VALUES (?, ?, ?, ?)",
                        (did, ns, ttl, txt),
                    )
                conn.commit()

    @staticmethod
    def _sanitize_fts_query(raw_query: str) -> str:
        tokens = re.findall(r"[\w\u0600-\u06FF]+", raw_query or "")
        if not tokens:
            return ""
        return " OR ".join(f'"{t}"' for t in tokens[:12])

    def search(self, query: str, namespace: str = "", limit: int = 8) -> List[Dict[str, Any]]:
        clean_q = self._sanitize_fts_query(query)
        if not clean_q:
            return []
        ns = (namespace or "").strip()
        lim = max(1, min(50, int(limit)))
        with self._lock:
            with closing(self._connect()) as conn:
                if self._fts5_available:
                    if ns:
                        rows = conn.execute(
                            """
                            SELECT doc_id, namespace, title, content, bm25(docs_fts) AS score
                            FROM docs_fts
                            WHERE docs_fts MATCH ? AND namespace = ?
                            ORDER BY score ASC
                            LIMIT ?
                            """,
                            (clean_q, ns, lim),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            """
                            SELECT doc_id, namespace, title, content, bm25(docs_fts) AS score
                            FROM docs_fts
                            WHERE docs_fts MATCH ?
                            ORDER BY score ASC
                            LIMIT ?
                            """,
                            (clean_q, lim),
                        ).fetchall()
                    return [
                        {
                            "doc_id": r["doc_id"],
                            "namespace": r["namespace"],
                            "title": r["title"],
                            "content": r["content"],
                            "score": round(-float(r["score"]), 4),
                            "engine": "sqlite_fts5_bm25",
                        }
                        for r in rows
                    ]
                # Fallback LIKE search if FTS5 disabled
                like = f"%{query.strip()}%"
                rows = conn.execute(
                    "SELECT doc_id, namespace, title, content FROM docs_fallback WHERE content LIKE ? OR title LIKE ? LIMIT ?",
                    (like, like, lim),
                ).fetchall()
                return [
                    {
                        "doc_id": r["doc_id"],
                        "namespace": r["namespace"],
                        "title": r["title"],
                        "content": r["content"],
                        "score": 1.0,
                        "engine": "sqlite_like",
                    }
                    for r in rows
                ]
