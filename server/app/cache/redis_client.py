"""
Redis cache.

Redis is OPTIONAL. It holds a hot copy of each session's message list so
repeated turns in the same conversation don't hit Postgres every time.

If Redis is down, every function here quietly becomes a no-op and the
repositories fall through to Postgres. You lose speed, never data.
"""
import json
from typing import Any

import redis.asyncio as aioredis

from app.config import config

_client: aioredis.Redis | None = None
_available = False


async def connect_redis() -> None:
    """Try to connect. Never raises - a missing cache is not a fatal error."""
    global _client, _available
    try:
        _client = aioredis.from_url(
            config.redis_url,
            decode_responses=True,
            socket_connect_timeout=3,
        )
        await _client.ping()
        _available = True
        print(f"[redis] connected -> {config.redis_url}")
    except Exception as err:
        _available = False
        _client = None
        print(
            f"[redis] unavailable ({err}) - running without cache.\n"
            "        Start it with:  brew services start redis"
        )


def is_cache_available() -> bool:
    return _available


async def cache_get(key: str) -> Any | None:
    """Read a JSON value. Returns None on a miss or any cache problem."""
    global _available
    if not _available or _client is None:
        return None
    try:
        raw = await _client.get(key)
        return json.loads(raw) if raw else None
    except Exception as err:
        print(f"[redis] get failed: {err}")
        _available = False
        return None


async def cache_set(key: str, value: Any, ttl_seconds: int | None = None) -> None:
    """Write a JSON value with the configured TTL."""
    global _available
    if not _available or _client is None:
        return
    try:
        ttl = config.redis_ttl_seconds if ttl_seconds is None else ttl_seconds
        await _client.set(key, json.dumps(value, default=str), ex=ttl)
    except Exception as err:
        print(f"[redis] set failed: {err}")
        _available = False


async def cache_delete(key: str) -> None:
    """Drop a key - called whenever the underlying Postgres rows change."""
    global _available
    if not _available or _client is None:
        return
    try:
        await _client.delete(key)
    except Exception as err:
        print(f"[redis] del failed: {err}")
        _available = False


async def close_redis() -> None:
    if _client is not None:
        await _client.aclose()


class CacheKeys:
    """Key naming kept in one place so it stays consistent."""

    @staticmethod
    def session_messages(session_id: str) -> str:
        return f"session:{session_id}:messages"

    @staticmethod
    def session(session_id: str) -> str:
        return f"session:{session_id}"

    @staticmethod
    def session_list() -> str:
        return "sessions:list"
