"""Cross-Session TTL Cache for Read-Only Web & Media Tools (00.39.0 v)."""

from collections import OrderedDict
import hashlib
import json
import threading
import time
from typing import Any, Dict, Optional


_CACHEABLE_CROSS_SESSION_TOOLS = frozenset({
    "web_search",
    "browse_url",
    "deep_research",
    "youtube_get_transcript",
    "media_extract_video_info",
    # Workspace reads are cached too and invalidated by the core on every mutation.
    "read_workspace_file",
    "list_workspace_files",
    "knowledge_search",
    "repo_inspect",
    "git_diff",
})


class CrossSessionToolCache:
    """Thread-safe LRU + TTL cache shared across agent sessions for expensive external reads."""

    def __init__(self, max_entries: int = 512, default_ttl: float = 300.0) -> None:
        self.max_entries = max(32, int(max_entries))
        self.default_ttl = max(5.0, float(default_ttl))
        self._store: "OrderedDict[str, tuple[float, str]]" = OrderedDict()
        self._lock = threading.RLock()

    @staticmethod
    def is_cacheable(tool_name: str) -> bool:
        return tool_name in _CACHEABLE_CROSS_SESSION_TOOLS

    @staticmethod
    def make_key(tool_name: str, arguments: Dict[str, Any]) -> str:
        raw = f"{tool_name}:{json.dumps(arguments or {}, sort_keys=True, ensure_ascii=False)}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, tool_name: str, arguments: Dict[str, Any], now_ts: Optional[float] = None) -> Optional[str]:
        if not self.is_cacheable(tool_name):
            return None
        key = self.make_key(tool_name, arguments)
        now = now_ts if now_ts is not None else time.monotonic()
        with self._lock:
            item = self._store.get(key)
            if item is None:
                return None
            exp, val = item
            if now >= exp:
                self._store.pop(key, None)
                return None
            self._store.move_to_end(key)
            return val

    def put(self, tool_name: str, arguments: Dict[str, Any], value: str, ttl: Optional[float] = None, now_ts: Optional[float] = None) -> None:
        if not self.is_cacheable(tool_name) or not value or '"error"' in value[:60]:
            return
        key = self.make_key(tool_name, arguments)
        now = now_ts if now_ts is not None else time.monotonic()
        exp = now + (float(ttl) if ttl is not None else self.default_ttl)
        with self._lock:
            self._store[key] = (exp, value)
            self._store.move_to_end(key)
            while len(self._store) > self.max_entries:
                self._store.popitem(last=False)

    def clear(self) -> int:
        with self._lock:
            count = len(self._store)
            self._store.clear()
            return count

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {"entries": len(self._store), "max_entries": self.max_entries}
