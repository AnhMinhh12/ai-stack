"""Redis-backed session state store with safe in-memory fallback.

Keys are isolated by hashed user identity, chat_id, and grant fingerprint so
multi-turn context survives container restarts/multi-worker scaling without
ever leaking state across users or permission scopes.
"""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import os
import threading
import time
from typing import Any

_KEY_PREFIX = "htmp:erp:session:v1"
_DEFAULT_TTL_SEC = 7200
_DEFAULT_MAX_MEMORY_CHATS = 512


def _short_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def grant_fingerprint(grant: dict | None) -> str:
    canonical = json.dumps(grant or {}, sort_keys=True, ensure_ascii=False, default=str)
    return _short_hash(canonical)


def session_identity(user: dict | None, chat_id: str) -> tuple[str, str] | None:
    cid = str(chat_id or "").strip()
    if not cid or not isinstance(user, dict):
        return None
    uid = str(user.get("id") or user.get("email") or "").strip()
    return (uid, cid) if uid else None


def _previous_user_question(history: list[dict] | tuple[dict, ...] | None) -> str | None:
    if not history:
        return None
    return next(
        (message.get("content") for message in reversed(history) if isinstance(message, dict) and message.get("role") == "user"),
        None,
    )


def _redis_key(uid: str, chat_id: str, grant_hash: str) -> str:
    return f"{_KEY_PREFIX}:{_short_hash(uid)}:{_short_hash(chat_id)}:{grant_hash}"


class SessionStateStore:
    """Stores compact multi-turn session state in Redis with in-memory fallback."""

    def __init__(
        self,
        *,
        redis_url: str | None = None,
        redis_client: Any = None,
        ttl_sec: int = _DEFAULT_TTL_SEC,
        max_memory_chats: int = _DEFAULT_MAX_MEMORY_CHATS,
    ) -> None:
        self._ttl_sec = max(60, int(ttl_sec))
        self._max_memory_chats = max(16, int(max_memory_chats))
        self._lock = threading.Lock()
        self._memory: OrderedDict[tuple[str, str, str], tuple[float, float, dict | None]] = OrderedDict()
        self._redis = redis_client
        self._redis_url = (redis_url or "").strip()
        self._redis_init_attempted = redis_client is not None

    @classmethod
    def from_env(cls) -> "SessionStateStore":
        if os.getenv("HTMP_SESSION_REDIS_DISABLED", "").strip().lower() in ("1", "true", "yes"):
            url = ""
        else:
            url = (os.getenv("HTMP_SESSION_REDIS_URL") or os.getenv("REDIS_URL") or "").strip()
        try:
            ttl = int(os.getenv("HTMP_SESSION_TTL_SEC", str(_DEFAULT_TTL_SEC)))
        except ValueError:
            ttl = _DEFAULT_TTL_SEC
        return cls(redis_url=url, ttl_sec=ttl)

    def _get_redis(self) -> Any:
        if self._redis is not None:
            return self._redis
        if self._redis_init_attempted or not self._redis_url:
            return None
        with self._lock:
            if self._redis is not None or self._redis_init_attempted:
                return self._redis
            self._redis_init_attempted = True
            try:
                import redis
                self._redis = redis.from_url(
                    self._redis_url,
                    socket_connect_timeout=0.5,
                    socket_timeout=0.5,
                    decode_responses=True,
                )
            except Exception:
                self._redis = None
            return self._redis

    @property
    def backend_name(self) -> str:
        return "redis" if self._get_redis() is not None else "memory"

    def get(self, user: dict | None, chat_id: str, history: list[dict] | None, grant: dict | None) -> dict | None:
        ident = session_identity(user, chat_id)
        if not ident:
            return None
        uid, cid = ident
        ghash = grant_fingerprint(grant)
        previous_question = _previous_user_question(history)
        if not previous_question:
            return None

        # 1. Try Redis first for cross-worker / post-restart durability
        client = self._get_redis()
        if client is not None:
            rkey = _redis_key(uid, cid, ghash)
            try:
                raw = client.get(rkey)
                if raw:
                    payload = json.loads(raw)
                    state = payload.get("state") if isinstance(payload, dict) else None
                    if (
                        isinstance(state, dict)
                        and payload.get("grant_hash") == ghash
                        and state.get("question") == previous_question
                    ):
                        return state
            except Exception:
                pass

        # 2. Fallback to local in-memory LRU cache
        now = time.time()
        mkey = (uid, cid, ghash)
        with self._lock:
            entry = self._memory.get(mkey)
            if not entry:
                return None
            saved_at, _order_ts, state = entry
            if now - saved_at > self._ttl_sec:
                self._memory.pop(mkey, None)
                return None
            if not isinstance(state, dict) or state.get("question") != previous_question:
                return None
            self._memory.move_to_end(mkey)
            return state

    def save(
        self,
        user: dict | None,
        chat_id: str,
        grant: dict | None,
        state: dict | None,
        started_epoch: float | None = None,
    ) -> str:
        ident = session_identity(user, chat_id)
        if not ident:
            return "skipped"
        uid, cid = ident
        ghash = grant_fingerprint(grant)
        now = time.time()
        order_ts = float(started_epoch) if started_epoch is not None else now

        # Always keep local memory fallback updated (guarding against out-of-order writes)
        mkey = (uid, cid, ghash)
        with self._lock:
            prev = self._memory.get(mkey)
            if prev and prev[1] > order_ts:
                return "stale"
            self._memory[mkey] = (now, order_ts, state)
            self._memory.move_to_end(mkey)
            while len(self._memory) > self._max_memory_chats:
                self._memory.popitem(last=False)

        client = self._get_redis()
        if client is not None:
            rkey = _redis_key(uid, cid, ghash)
            try:
                if state is None:
                    client.delete(rkey)
                else:
                    existing_raw = client.get(rkey)
                    if existing_raw:
                        existing = json.loads(existing_raw)
                        if isinstance(existing, dict) and float(existing.get("ts", 0)) > order_ts:
                            return "stale"
                    blob = json.dumps(
                        {"ts": order_ts, "saved_at": now, "grant_hash": ghash, "state": state},
                        ensure_ascii=False,
                        default=str,
                    )
                    client.setex(rkey, self._ttl_sec, blob)
                return "redis"
            except Exception:
                return "memory_fallback"
        return "memory"

    def clear_memory(self) -> None:
        with self._lock:
            self._memory.clear()
