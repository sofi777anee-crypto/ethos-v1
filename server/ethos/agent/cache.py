"""SQLite-backed LLM Response Cache (GPTCache-inspired, zero external dependencies)."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from typing import Any, Dict, Optional

from .db import managed_connection


class LLMCache:
    """Caches deterministic LLM responses by (model, system_prompt, messages_tail) to cut API cost."""

    def __init__(self, db_path: Path, ttl_seconds: int = 3600) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.ttl_seconds = ttl_seconds
        self.hits = 0
        self.misses = 0
        self._init_db()

    def _init_db(self) -> None:
        with managed_connection(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS llm_cache ("
                "cache_key TEXT PRIMARY KEY, model TEXT, response_json TEXT, created_at REAL)"
            )

    @staticmethod
    def make_key(model: str, system_prompt: str, messages_payload: Any) -> str:
        raw = json.dumps(
            {"model": model, "sys": system_prompt, "msgs": messages_payload},
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, cache_key: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        with managed_connection(sqlite3.connect(self.db_path)) as conn:
            row = conn.execute(
                "SELECT response_json, created_at FROM llm_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if not row:
                self.misses += 1
                return None
            resp_json, created_at = row
            if self.ttl_seconds > 0 and (now - float(created_at)) > self.ttl_seconds:
                conn.execute("DELETE FROM llm_cache WHERE cache_key = ?", (cache_key,))
                self.misses += 1
                return None
            self.hits += 1
            return json.loads(resp_json)

    def put(self, cache_key: str, model: str, response_dict: Dict[str, Any]) -> None:
        with managed_connection(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO llm_cache (cache_key, model, response_json, created_at) VALUES (?, ?, ?, ?)",
                (cache_key, model, json.dumps(response_dict, ensure_ascii=False), time.time()),
            )

    def invalidate(self, *, model_prefix: str = "", all_: bool = False) -> int:
        with managed_connection(sqlite3.connect(self.db_path)) as conn:
            if all_:
                cur = conn.execute("DELETE FROM llm_cache")
            elif model_prefix:
                cur = conn.execute("DELETE FROM llm_cache WHERE model LIKE ?", (model_prefix + "%",))
            else:
                return 0
            return int(cur.rowcount or 0)

    def clear_expired(self, now_ts: Optional[float] = None) -> int:
        if self.ttl_seconds <= 0:
            return 0
        cutoff = (now_ts if now_ts is not None else time.time()) - self.ttl_seconds
        with managed_connection(sqlite3.connect(self.db_path)) as conn:
            cur = conn.execute("DELETE FROM llm_cache WHERE created_at < ?", (cutoff,))
            return int(cur.rowcount or 0)

    def stats(self) -> Dict[str, Any]:
        with managed_connection(sqlite3.connect(self.db_path)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM llm_cache").fetchone()[0]
        return {"entries": count, "hits": self.hits, "misses": self.misses, "updated_at": datetime.now(timezone.utc).isoformat()}


class UnifiedCache:
    """SQLite-backed unified cache for reads, search, tool results and semantic responses.

    Entries live in namespaces (``tool``, ``read``, ``search``, ``semantic``, ``llm``)
    and may carry tags so callers can invalidate precisely by namespace, tag or key
    prefix after any workspace/profile mutation.
    """

    def __init__(self, db_path: Path, default_ttl: float = 900.0, max_entries: int = 5000) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.default_ttl = max(5.0, float(default_ttl))
        self.max_entries = max(64, int(max_entries))
        self.hits = 0
        self.misses = 0
        self.invalidations = 0
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with managed_connection(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cache_entries (
                    namespace TEXT NOT NULL,
                    cache_key TEXT NOT NULL,
                    value_json TEXT NOT NULL,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    expires_at REAL NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    hits INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (namespace, cache_key)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cache_exp ON cache_entries(expires_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cache_ns ON cache_entries(namespace)")

    def get(self, namespace: str, key: str, *, now_ts: Optional[float] = None, touch: bool = True) -> Any:
        ns = str(namespace or "default")
        ck = str(key or "")
        now = now_ts if now_ts is not None else time.time()
        with managed_connection(self._connect()) as conn:
            row = conn.execute(
                "SELECT value_json, expires_at FROM cache_entries WHERE namespace = ? AND cache_key = ?",
                (ns, ck),
            ).fetchone()
            if row is None:
                self.misses += 1
                return None
            if now >= float(row["expires_at"]):
                conn.execute("DELETE FROM cache_entries WHERE namespace = ? AND cache_key = ?", (ns, ck))
                self.misses += 1
                return None
            if touch:
                conn.execute(
                    "UPDATE cache_entries SET updated_at = ?, hits = hits + 1 WHERE namespace = ? AND cache_key = ?",
                    (now, ns, ck),
                )
            self.hits += 1
            try:
                parsed = json.loads(row["value_json"])
                return parsed.get("v") if isinstance(parsed, dict) and "v" in parsed else parsed
            except ValueError:
                return None

    def put(
        self,
        namespace: str,
        key: str,
        value: Any,
        *,
        ttl: Optional[float] = None,
        tags: Optional[list] = None,
        now_ts: Optional[float] = None,
    ) -> None:
        ns = str(namespace or "default")
        ck = str(key or "")
        if not ck:
            return
        now = now_ts if now_ts is not None else time.time()
        exp = now + (float(ttl) if ttl is not None else self.default_ttl)
        tag_list = sorted({str(t) for t in (tags or []) if str(t)})
        payload = json.dumps({"v": value}, ensure_ascii=False, default=str)
        with managed_connection(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO cache_entries(namespace, cache_key, value_json, tags_json, expires_at, created_at, updated_at, hits)
                VALUES(?, ?, ?, ?, ?, ?, ?, 0)
                ON CONFLICT(namespace, cache_key) DO UPDATE SET
                    value_json = excluded.value_json,
                    tags_json = excluded.tags_json,
                    expires_at = excluded.expires_at,
                    updated_at = excluded.updated_at
                """,
                (ns, ck, payload, json.dumps(tag_list, ensure_ascii=False), exp, now, now),
            )
            count = conn.execute("SELECT COUNT(*) FROM cache_entries").fetchone()[0]
            if count > self.max_entries:
                overflow = count - self.max_entries
                conn.execute(
                    """
                    DELETE FROM cache_entries WHERE rowid IN (
                        SELECT rowid FROM cache_entries ORDER BY updated_at ASC LIMIT ?
                    )
                    """,
                    (overflow,),
                )

    def invalidate(
        self,
        *,
        namespace: str = "",
        namespaces: Optional[list] = None,
        tags: Optional[list] = None,
        key_prefix: str = "",
        all_: bool = False,
    ) -> int:
        with managed_connection(self._connect()) as conn:
            if all_:
                cur = conn.execute("DELETE FROM cache_entries")
                self.invalidations += int(cur.rowcount or 0)
                return int(cur.rowcount or 0)
            removed = 0
            ns_list = list(namespaces or [])
            if namespace:
                ns_list.append(namespace)
            if ns_list:
                placeholders = ",".join("?" for _ in ns_list)
                cur = conn.execute(f"DELETE FROM cache_entries WHERE namespace IN ({placeholders})", ns_list)
                removed += int(cur.rowcount or 0)
            if tags:
                wanted = {str(t) for t in tags}
                rows = conn.execute("SELECT namespace, cache_key, tags_json FROM cache_entries").fetchall()
                for row in rows:
                    try:
                        row_tags = set(json.loads(row["tags_json"] or "[]"))
                    except ValueError:
                        row_tags = set()
                    if row_tags & wanted:
                        conn.execute(
                            "DELETE FROM cache_entries WHERE namespace = ? AND cache_key = ?",
                            (row["namespace"], row["cache_key"]),
                        )
                        removed += 1
            if key_prefix:
                cur = conn.execute("DELETE FROM cache_entries WHERE cache_key LIKE ?", (key_prefix + "%",))
                removed += int(cur.rowcount or 0)
            self.invalidations += removed
            return removed

    def cleanup_expired(self, now_ts: Optional[float] = None) -> int:
        now = now_ts if now_ts is not None else time.time()
        with managed_connection(self._connect()) as conn:
            cur = conn.execute("DELETE FROM cache_entries WHERE expires_at <= ?", (now,))
            return int(cur.rowcount or 0)

    def stats(self) -> Dict[str, Any]:
        with managed_connection(self._connect()) as conn:
            total = conn.execute("SELECT COUNT(*) FROM cache_entries").fetchone()[0]
            by_ns = {
                row["namespace"]: row["c"]
                for row in conn.execute(
                    "SELECT namespace, COUNT(*) AS c FROM cache_entries GROUP BY namespace"
                ).fetchall()
            }
            hits = conn.execute("SELECT COALESCE(SUM(hits), 0) FROM cache_entries").fetchone()[0]
        return {
            "entries": int(total),
            "by_namespace": by_ns,
            "hits": int(hits),
            "session_hits": self.hits,
            "session_misses": self.misses,
            "invalidations": self.invalidations,
        }


class CacheHub:
    """Coordinates the LLM, tool, semantic and unified caches with correct invalidation."""

    def __init__(
        self,
        data_dir: Path,
        *,
        llm_cache: Optional[LLMCache] = None,
        persistent_tool_cache: Any = None,
        semantic_cache: Any = None,
        unified_cache: Optional[UnifiedCache] = None,
    ) -> None:
        root = Path(data_dir)
        if llm_cache is None:
            llm_cache = LLMCache(root / "llm_cache.db")
        if persistent_tool_cache is None:
            from .persistent_cache import PersistentToolCache

            persistent_tool_cache = PersistentToolCache(root / "tool_cache.db")
        if semantic_cache is None:
            from .persistent_cache import SemanticQueryCache

            semantic_cache = SemanticQueryCache(root / "semantic_cache.db")
        self.llm = llm_cache
        self.tools = persistent_tool_cache
        self.semantic = semantic_cache
        self.unified = unified_cache or UnifiedCache(root / "unified_cache.db")

    @staticmethod
    def tool_key(tool_name: str, arguments: Any) -> str:
        raw = f"{tool_name}:{json.dumps(arguments if isinstance(arguments, dict) else {}, sort_keys=True, ensure_ascii=False)}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get_tool(self, tool_name: str, arguments: Any, *, cacheable: bool = True, now_ts: Optional[float] = None) -> Optional[str]:
        if not cacheable:
            return None
        key = self.tool_key(tool_name, arguments)
        val = self.unified.get("tool", key, now_ts=now_ts)
        if val is not None:
            return str(val)
        legacy = self.tools.get(tool_name, arguments or {}, now_ts=now_ts)
        if legacy is not None:
            self.unified.put("tool", key, legacy, tags=[tool_name], now_ts=now_ts)
            return legacy
        return None

    def put_tool(self, tool_name: str, arguments: Any, value: str, *, cacheable: bool = True, ttl: Optional[float] = None, now_ts: Optional[float] = None) -> None:
        if not cacheable or not value or '"error"' in value[:60]:
            return
        key = self.tool_key(tool_name, arguments)
        self.unified.put("tool", key, value, ttl=ttl, tags=[tool_name], now_ts=now_ts)
        self.tools.put(tool_name, arguments or {}, value, ttl=ttl, now_ts=now_ts)

    def get_read(self, key: str, now_ts: Optional[float] = None) -> Any:
        return self.unified.get("read", key, now_ts=now_ts)

    def put_read(self, key: str, value: Any, *, ttl: Optional[float] = None, tags: Optional[list] = None) -> None:
        self.unified.put("read", key, value, ttl=ttl, tags=tags or ["read"])

    def get_search(self, key: str, now_ts: Optional[float] = None) -> Any:
        return self.unified.get("search", key, now_ts=now_ts)

    def put_search(self, key: str, value: Any, *, ttl: Optional[float] = None, tags: Optional[list] = None) -> None:
        self.unified.put("search", key, value, ttl=ttl, tags=tags or ["search"])

    def invalidate_after_mutation(self, *, tool_name: str = "") -> Dict[str, int]:
        """Invalidates every cache whose entries can depend on mutable workspace/profile state."""
        removed_unified = self.unified.invalidate(namespaces=["tool", "read", "search", "semantic"])
        removed_tools = 0
        if hasattr(self.tools, "invalidate"):
            removed_tools = int(self.tools.invalidate(all_=True) or 0)
        removed_semantic = 0
        if hasattr(self.semantic, "invalidate"):
            removed_semantic = int(self.semantic.invalidate(all_=True) or 0)
        return {
            "unified": removed_unified,
            "tools": removed_tools,
            "semantic": removed_semantic,
            "tool": tool_name,
        }

    def invalidate_all(self) -> Dict[str, int]:
        res = self.invalidate_after_mutation(tool_name="*")
        res["llm"] = int(self.llm.invalidate(all_=True) or 0) if hasattr(self.llm, "invalidate") else 0
        res["unified_all"] = int(self.unified.invalidate(all_=True) or 0)
        return res

    def stats(self) -> Dict[str, Any]:
        return {
            "llm": self.llm.stats(),
            "tools": self.tools.stats() if hasattr(self.tools, "stats") else {},
            "semantic": self.semantic.stats() if hasattr(self.semantic, "stats") else {},
            "unified": self.unified.stats(),
        }
