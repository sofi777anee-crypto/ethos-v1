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

    def stats(self) -> Dict[str, Any]:
        with managed_connection(sqlite3.connect(self.db_path)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM llm_cache").fetchone()[0]
        return {"entries": count, "hits": self.hits, "misses": self.misses, "updated_at": datetime.now(timezone.utc).isoformat()}
