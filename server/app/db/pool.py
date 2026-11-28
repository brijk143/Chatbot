"""
PostgreSQL connection pool (asyncpg).

Postgres is REQUIRED: it stores the conversation history that makes this
chatbot context-aware. If it is unreachable the server refuses to start,
with a message telling you exactly how to fix it.
"""
import re
from pathlib import Path

import asyncpg

from app.config import config

_pool: asyncpg.Pool | None = None


def get_pool() -> asyncpg.Pool:
    """The live pool. Raises if the app never started it."""
    if _pool is None:
        raise RuntimeError("Postgres pool is not initialised - call connect_postgres() first")
    return _pool


def _uses_transaction_pooler(dsn: str) -> bool:
    """
    Is this connection going through PgBouncer in transaction mode?

    Neon and Supabase both offer a "pooled" endpoint that is PgBouncer in
    transaction mode, which does NOT support prepared statements - a server
    connection is handed to a different client between statements, so a
    cached statement name collides with one someone else already created.

    asyncpg prepares and caches statements by default, so against a pooled
    endpoint it fails with:

        prepared statement "__asyncpg_stmt_1__" already exists   (42P05)

    Neon marks these hosts with `-pooler`; Supabase uses port 6543.
    """
    return "-pooler" in dsn or ":6543" in dsn


async def connect_postgres() -> None:
    """Open the pool, or explain how to start Postgres."""
    global _pool

    pooled = _uses_transaction_pooler(config.database_url)

    try:
        _pool = await asyncpg.create_pool(
            dsn=config.database_url,
            min_size=1,
            max_size=10,
            command_timeout=30,
            timeout=5,
            # Turning the cache off costs a re-parse per query - a fraction of
            # a millisecond - and is the only way to speak to a transaction
            # pooler at all. Local Postgres keeps the cache.
            statement_cache_size=0 if pooled else 100,
        )
        async with _pool.acquire() as conn:
            await conn.execute("SELECT 1")
        print(f"[postgres] connected -> {redact_url(config.database_url)}")
        if pooled:
            print("[postgres] pooled endpoint detected - prepared statements disabled")
    except Exception as err:
        raise RuntimeError(
            f"Cannot reach PostgreSQL at {redact_url(config.database_url)}\n"
            f"  {err}\n\n"
            "Postgres holds the conversation history, so it is required.\n\n"
            "Running locally? Start it with:\n"
            "  brew services start postgresql@18\n"
            "  createdb chatbot\n\n"
            "Using a hosted database? Check DATABASE_URL, and that the host is\n"
            "reachable from here - a provider's INTERNAL url only resolves from\n"
            "inside their own network.\n"
        ) from err


async def close_postgres() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def run_migrations() -> None:
    """Create the tables. Safe to run repeatedly - everything is IF NOT EXISTS."""
    sql = (Path(__file__).parent / "schema.sql").read_text()
    async with get_pool().acquire() as conn:
        await conn.execute(sql)
    print("[postgres] schema is up to date")


def redact_url(url: str) -> str:
    """Never print a password that might be embedded in the connection string."""
    return re.sub(r"//([^:/]+):[^@]+@", r"//\1:****@", url)
