"""Hybrid SQLite FTS5 + Cosine/Overlap Knowledge Base for workspace RAG retrieval."""

from collections import Counter
import math
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List

from .db import managed_connection


def _tokenize(text: str) -> List[str]:
    return re.findall(r"[A-Za-z0-9_\u0600-\u06FF]{2,}", (text or "").lower())


def _cosine(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    common = set(a.keys()) & set(b.keys())
    num = sum(a[k] * b[k] for k in common)
    if num == 0:
        return 0.0
    den = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return num / den if den else 0.0


class KnowledgeBase:
    """Indexes text, Markdown, code, and JSON files into SQLite FTS5 with overlap chunking & cosine fallback."""

    TEXT_EXTENSIONS = {".txt", ".md", ".py", ".json", ".csv", ".yaml", ".yml", ".html", ".sh"}

    def __init__(self, db_path: Path, workspace_dir: Path) -> None:
        self.db_path = db_path.resolve()
        self.workspace_dir = workspace_dir.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path))

    def _init_db(self) -> None:
        with managed_connection(self._connect()) as conn:
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks
                USING fts5(doc_path, chunk_index, content, tokenize='porter unicode61')
                """
            )
            conn.commit()

    def index_text(self, doc_path: str, text: str, chunk_size: int = 800, overlap: int = 120) -> int:
        step = max(100, chunk_size - max(0, overlap))
        chunks: List[str] = []
        i = 0
        while i < len(text):
            piece = text[i : i + chunk_size]
            if piece.strip():
                chunks.append(piece)
            if i + chunk_size >= len(text):
                break
            i += step
        with managed_connection(self._connect()) as conn:
            conn.execute("DELETE FROM kb_chunks WHERE doc_path = ?", (doc_path,))
            for idx, chunk in enumerate(chunks):
                conn.execute(
                    "INSERT INTO kb_chunks (doc_path, chunk_index, content) VALUES (?, ?, ?)",
                    (doc_path, str(idx), chunk),
                )
            conn.commit()
        return len(chunks)

    def replace_namespace(self, namespace: str, documents: Dict[str, str]) -> Dict[str, int]:
        """Atomically replace all indexed documents under a managed path prefix."""
        prefix = namespace.rstrip("/") + "/"
        chunk_size, overlap = 800, 120
        step = chunk_size - overlap
        prepared: List[tuple[str, List[str]]] = []
        for raw_path, raw_text in documents.items():
            path = str(raw_path).replace("\\", "/").lstrip("/")
            text = str(raw_text or "")
            if not path.startswith(prefix) or not text.strip():
                continue
            pieces: List[str] = []
            for start in range(0, len(text), step):
                piece = text[start : start + chunk_size]
                if piece.strip():
                    pieces.append(piece)
                if start + chunk_size >= len(text):
                    break
            prepared.append((path, pieces))

        chunks_count = 0
        with managed_connection(self._connect()) as conn:
            existing = [row[0] for row in conn.execute(
                "SELECT DISTINCT doc_path FROM kb_chunks WHERE substr(doc_path, 1, ?) = ?",
                (len(prefix), prefix),
            ).fetchall()]
            for old_path in existing:
                conn.execute("DELETE FROM kb_chunks WHERE doc_path = ?", (old_path,))
            for path, pieces in prepared:
                for idx, piece in enumerate(pieces):
                    conn.execute(
                        "INSERT INTO kb_chunks (doc_path, chunk_index, content) VALUES (?, ?, ?)",
                        (path, str(idx), piece),
                    )
                chunks_count += len(pieces)
            conn.commit()
        return {"documents_indexed": len(prepared), "chunks_indexed": chunks_count}

    def index_workspace(self, subdir: str = ".") -> Dict[str, int]:
        target = (self.workspace_dir / subdir).resolve()
        if not target.is_relative_to(self.workspace_dir) or not target.exists():
            return {"files_indexed": 0, "chunks_indexed": 0}
        files_count = 0
        chunks_count = 0
        for p in sorted(target.rglob("*")):
            if p.is_file() and p.suffix.lower() in self.TEXT_EXTENSIONS:
                rel = str(p.relative_to(self.workspace_dir))
                text = p.read_text(encoding="utf-8", errors="replace")
                if text.strip():
                    chunks_count += self.index_text(rel, text)
                    files_count += 1
        return {"files_indexed": files_count, "chunks_indexed": chunks_count}

    def search(self, query: str, limit: int = 5, path_prefix: str = "") -> List[Dict[str, Any]]:
        q = query.strip()
        if not q or limit <= 0:
            return []
        tokens = _tokenize(q)
        fts_query = " OR ".join('"' + token.replace('"', '""') + '"' for token in tokens)
        path_clause = " AND substr(doc_path, 1, ?) = ?" if path_prefix else ""
        path_params = (len(path_prefix), path_prefix) if path_prefix else ()
        results: List[Dict[str, Any]] = []
        seen_paths: set[str] = set()
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            if fts_query:
                try:
                    rows = conn.execute(
                        """
                        SELECT doc_path, chunk_index,
                               snippet(kb_chunks, 2, '[', ']', '...', 24) AS snippet,
                               bm25(kb_chunks) AS score
                        FROM kb_chunks
                        WHERE kb_chunks MATCH ?
                        """ + path_clause + """
                        ORDER BY score
                        LIMIT ?
                        """,
                        (fts_query, *path_params, max(limit * 4, 20)),
                    ).fetchall()
                    for row in rows:
                        doc_path = str(row["doc_path"])
                        if doc_path in seen_paths:
                            continue
                        seen_paths.add(doc_path)
                        results.append(dict(row))
                        if len(results) >= limit:
                            break
                except sqlite3.OperationalError:
                    results = []
                    seen_paths = set()

            if len(results) < limit and tokens:
                q_vec = Counter(tokens)
                all_rows = conn.execute(
                    "SELECT doc_path, chunk_index, content FROM kb_chunks WHERE 1=1" + path_clause,
                    path_params,
                ).fetchall()
                scored: List[tuple[float, Dict[str, Any]]] = []
                for r in all_rows:
                    doc_path = str(r["doc_path"])
                    if doc_path in seen_paths:
                        continue
                    sim = _cosine(q_vec, Counter(_tokenize(r["content"])))
                    if sim > 0.0:
                        scored.append(
                            (
                                sim,
                                {
                                    "doc_path": doc_path,
                                    "chunk_index": r["chunk_index"],
                                    "snippet": r["content"][:260],
                                    "score": round(sim, 4),
                                },
                            )
                        )
                scored.sort(key=lambda x: x[0], reverse=True)
                for _, item in scored:
                    if item["doc_path"] in seen_paths:
                        continue
                    seen_paths.add(item["doc_path"])
                    results.append(item)
                    if len(results) >= limit:
                        break
        return results

