"""
Session management - creating, listing and updating conversations.

A "session" is one chat thread. Its id is what the client sends back on
every turn, and it is how the server knows which history to load.
"""
from typing import Any
from uuid import UUID

from app.cache.redis_client import CacheKeys, cache_delete, cache_get, cache_set
from app.db.pool import get_pool


def _row_to_dict(row: Any) -> dict | None:
    """asyncpg returns Record objects; the API speaks plain dicts/JSON."""
    if row is None:
        return None
    data = dict(row)
    for key, value in data.items():
        if isinstance(value, UUID):
            data[key] = str(value)
        elif hasattr(value, "isoformat"):
            data[key] = value.isoformat()
    return data


async def create_session(title: str | None = None) -> dict:
    """Create a new, empty conversation."""
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO sessions (title) VALUES ($1) RETURNING *", title or "New chat"
        )
    await cache_delete(CacheKeys.session_list())
    return _row_to_dict(row)


async def list_sessions(limit: int = 50) -> list[dict]:
    """All conversations, most recently used first (for the sidebar)."""
    cached = await cache_get(CacheKeys.session_list())
    if cached is not None:
        return cached

    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT s.*, COUNT(m.id)::int AS message_count
              FROM sessions s
              LEFT JOIN messages m ON m.session_id = s.id
             GROUP BY s.id
             ORDER BY s.updated_at DESC
             LIMIT $1
            """,
            limit,
        )

    sessions = [_row_to_dict(r) for r in rows]
    # Short TTL: the list changes on every single turn.
    await cache_set(CacheKeys.session_list(), sessions, 60)
    return sessions


async def get_session(session_id: str) -> dict | None:
    """One conversation by id, or None."""
    cached = await cache_get(CacheKeys.session(session_id))
    if cached is not None:
        return cached

    async with get_pool().acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM sessions WHERE id = $1", UUID(session_id))

    session = _row_to_dict(row)
    if session is None:
        return None

    await cache_set(CacheKeys.session(session_id), session)
    return session


async def touch_session(session_id: str) -> None:
    """Bump updated_at so the session floats to the top of the sidebar."""
    async with get_pool().acquire() as conn:
        await conn.execute(
            "UPDATE sessions SET updated_at = now() WHERE id = $1", UUID(session_id)
        )
    await invalidate_session(session_id)


async def rename_session(session_id: str, title: str) -> dict | None:
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE sessions SET title = $2, updated_at = now() WHERE id = $1 RETURNING *",
            UUID(session_id),
            title,
        )
    await invalidate_session(session_id)
    return _row_to_dict(row)


async def save_summary(session_id: str, summary: str, summarized_through_id: int) -> dict | None:
    """
    Store a freshly generated summary of the older turns, and record how far
    through the history that summary reaches.
    """
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            UPDATE sessions
               SET summary = $2, summarized_through_id = $3, updated_at = now()
             WHERE id = $1
             RETURNING *
            """,
            UUID(session_id),
            summary,
            summarized_through_id,
        )
    await invalidate_session(session_id)
    return _row_to_dict(row)


async def delete_session(session_id: str) -> None:
    # Messages disappear too, via ON DELETE CASCADE in the schema.
    async with get_pool().acquire() as conn:
        await conn.execute("DELETE FROM sessions WHERE id = $1", UUID(session_id))
    await invalidate_session(session_id)
    await cache_delete(CacheKeys.session_messages(session_id))


async def invalidate_session(session_id: str) -> None:
    """Drop every cached copy of this session. Called after any write."""
    await cache_delete(CacheKeys.session(session_id))
    await cache_delete(CacheKeys.session_list())
