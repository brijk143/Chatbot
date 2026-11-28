"""
Conversation history - reading and appending messages.

Read path:  Redis first, Postgres on a miss (then warm the cache).
Write path: Postgres always, then drop the cached copy.

That ordering is what keeps the cache from ever serving stale history.
"""
import json
from uuid import UUID

from app.cache.redis_client import CacheKeys, cache_delete, cache_get, cache_set
from app.db.pool import get_pool
from app.repositories.session_repository import _row_to_dict, invalidate_session
from app.utils.tokens import estimate_tokens


def _decode(row: dict | None) -> dict | None:
    """
    asyncpg hands back JSONB as a string, so `sources` needs parsing.

    `sources` holds the document passages an answer was built from. Keeping
    them on the message is what lets you scroll back to a reply from last
    week and still see where it came from.
    """
    if row is None:
        return None
    raw = row.get("sources")
    if isinstance(raw, str):
        try:
            row["sources"] = json.loads(raw)
        except ValueError:
            row["sources"] = None
    return row


async def get_messages(session_id: str) -> list[dict]:
    """Every message in a session, oldest first."""
    key = CacheKeys.session_messages(session_id)

    cached = await cache_get(key)
    if cached is not None:
        return cached

    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, role, content, token_estimate, sources, created_at
              FROM messages
             WHERE session_id = $1
             ORDER BY id ASC
            """,
            UUID(session_id),
        )

    messages = [_decode(_row_to_dict(r)) for r in rows]
    await cache_set(key, messages)
    return messages


async def add_message(
    session_id: str, role: str, content: str, sources: list | None = None
) -> dict:
    """
    Append one message and return the stored row.

    `sources` is only ever set on an assistant reply that used retrieved
    document passages; every other message stores NULL.
    """
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO messages (session_id, role, content, token_estimate, sources)
            VALUES ($1, $2, $3, $4, $5)
            RETURNING id, role, content, token_estimate, sources, created_at
            """,
            UUID(session_id),
            role,
            content,
            estimate_tokens(content),
            json.dumps(sources) if sources else None,
        )

    # The history changed, so the cached list is now wrong.
    await cache_delete(CacheKeys.session_messages(session_id))
    await invalidate_session(session_id)

    return _decode(_row_to_dict(row))


async def clear_messages(session_id: str) -> None:
    """Remove every message in a session but keep the session itself."""
    async with get_pool().acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM messages WHERE session_id = $1", UUID(session_id))
            await conn.execute(
                "UPDATE sessions SET summary = NULL, summarized_through_id = NULL WHERE id = $1",
                UUID(session_id),
            )
    await cache_delete(CacheKeys.session_messages(session_id))
    await invalidate_session(session_id)
