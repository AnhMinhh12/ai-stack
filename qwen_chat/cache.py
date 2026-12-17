"""Bounded in-memory TTL cache for public Qwen RSS feeds and fetched articles.

Only caches public, non-empty, validated results (never errors or private data).
Set env QWEN_WEB_CACHE_ENABLED=0 to bypass immediately.
"""

from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict
from typing import Any


def cache_enabled() -> bool:
    return os.environ.get("QWEN_WEB_CACHE_ENABLED", "1").strip().lower() not in (
        "0",
        "false",
        "off",
        "no",
    )


class TTLCache:
    """Thread-safe LRU + TTL cache with bounded capacity."""

    def __init__(self, maxsize: int = 256):
        self._maxsize = max(1, maxsize)
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        if not cache_enabled():
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if now >= expires_at:
                self._data.pop(key, None)
                return None
            self._data.move_to_end(key)
            return value

    def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        if not cache_enabled() or ttl_seconds <= 0:
            return
        expires_at = time.monotonic() + ttl_seconds
        with self._lock:
            self._data[key] = (expires_at, value)
            self._data.move_to_end(key)
            while len(self._data) > self._maxsize:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


RSS_FEED_TTL_SECONDS = 300.0
ARTICLE_TTL_SECONDS = 900.0

RSS_CACHE = TTLCache(maxsize=64)
ARTICLE_CACHE = TTLCache(maxsize=256)

# Search metadata only. Full text is fetched with the current WebUI permissions.
SEARCH_CACHE = TTLCache(maxsize=128)
SEARCH_TTL_SECONDS = 180.0
