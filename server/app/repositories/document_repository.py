"""
Documents, their chunks, and which chats may search them.

Note what is missing here: Redis. The session repositories cache heavily,
but the document list carries an ingestion STATUS that the browser polls
every second or two while a file is being embedded. Caching that would mean
showing "embedding..." for a minute after it finished - so these reads go
straight to Postgres every time. A cache is only worth having when staleness
is harmless.
"""
import json
from uuid import UUID

from app.db.pool import get_pool
from app.repositories.session_repository import _row_to_dict, invalidate_session
from app.utils.tokens import estimate_tokens

# Everything the API returns about a document. `stored_path` is deliberately
# excluded - a filesystem path is server-side detail, not something the
# browser needs or should see.
_FIELDS = """
    id, filename, source_type, byte_size, status, error,
    chunk_count, token_estimate, created_at, updated_at
"""


# ------------------------------------------------------------------
#  Documents
# ------------------------------------------------------------------

async def create_document(filename: str, source_type: str) -> dict:
    """Register a document before its bytes have even been read."""
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            f"INSERT INTO documents (filename, source_type) VALUES ($1, $2) RETURNING {_FIELDS}",
            filename,
            source_type,
        )
    return _row_to_dict(row)


async def set_document_file(
    document_id: str, stored_path: str | None, byte_size: int, content_sha256: str | None
) -> None:
    """Record where the bytes landed, once they are safely written."""
    async with get_pool().acquire() as conn:
        await conn.execute(
            """
            UPDATE documents
               SET stored_path = $2, byte_size = $3, content_sha256 = $4, updated_at = now()
             WHERE id = $1
            """,
            UUID(document_id),
            stored_path,
            byte_size,
            content_sha256,
        )


async def find_ready_by_sha(content_sha256: str) -> dict | None:
    """
    An identical file already embedded? Reuse it rather than paying again.
    Matched on the bytes, so a renamed copy still counts as the same file.
    """
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            f"""
            SELECT {_FIELDS} FROM documents
             WHERE content_sha256 = $1 AND status = 'ready'
             ORDER BY created_at ASC LIMIT 1
            """,
            content_sha256,
        )
    return _row_to_dict(row)


async def get_document(document_id: str) -> dict | None:
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            f"SELECT {_FIELDS} FROM documents WHERE id = $1", UUID(document_id)
        )
    return _row_to_dict(row)


async def get_document_path(document_id: str) -> str | None:
    """The on-disk path, for the ingest job and for deletion."""
    async with get_pool().acquire() as conn:
        return await conn.fetchval(
            "SELECT stored_path FROM documents WHERE id = $1", UUID(document_id)
        )


async def list_documents() -> list[dict]:
    """The whole library, newest first, with live embedding progress."""
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT d.id, d.filename, d.source_type, d.byte_size, d.status, d.error,
                   d.chunk_count, d.token_estimate, d.created_at, d.updated_at,
                   COUNT(c.id) FILTER (WHERE c.embedding IS NOT NULL)::int AS embedded_count
              FROM documents d
              LEFT JOIN document_chunks c ON c.document_id = d.id
             GROUP BY d.id
             ORDER BY d.created_at DESC
            """
        )
    return [_row_to_dict(r) for r in rows]


async def set_status(document_id: str, status: str, error: str | None = None) -> None:
    async with get_pool().acquire() as conn:
        await conn.execute(
            "UPDATE documents SET status = $2, error = $3, updated_at = now() WHERE id = $1",
            UUID(document_id),
            status,
            error,
        )


async def set_ready(document_id: str, chunk_count: int, token_estimate: int) -> None:
    async with get_pool().acquire() as conn:
        await conn.execute(
            """
            UPDATE documents
               SET status = 'ready', error = NULL, chunk_count = $2,
                   token_estimate = $3, updated_at = now()
             WHERE id = $1
            """,
            UUID(document_id),
            chunk_count,
            token_estimate,
        )


async def set_failed(document_id: str, error: str) -> None:
    """
    The only way a background failure reaches anyone.

    The message is truncated AND is always our own wording - never raw file
    content - so that a parser choking on a confidential document cannot
    spill part of it into a column the browser displays.
    """
    await set_status(document_id, "failed", error[:500])


async def sweep_stuck_documents() -> int:
    """
    Called at startup. A document left mid-ingest by a server restart would
    otherwise sit at "embedding" forever, because the task that owned it no
    longer exists.
    """
    async with get_pool().acquire() as conn:
        result = await conn.execute(
            """
            UPDATE documents
               SET status = 'failed',
                   error  = 'Interrupted by a server restart - press Reindex to finish.',
                   updated_at = now()
             WHERE status IN ('uploaded', 'parsing', 'embedding')
            """
        )
    # asyncpg returns a tag like "UPDATE 3".
    return int(result.rsplit(" ", 1)[-1]) if result else 0


async def delete_document(document_id: str) -> str | None:
    """Delete the document and every chunk (CASCADE). Returns its file path."""
    async with get_pool().acquire() as conn:
        return await conn.fetchval(
            "DELETE FROM documents WHERE id = $1 RETURNING stored_path", UUID(document_id)
        )


# ------------------------------------------------------------------
#  Chunks
# ------------------------------------------------------------------

async def replace_chunks(document_id: str, chunks: list) -> list[dict]:
    """
    Store a document's chunks, replacing any previous generation.

    Deleting first is what makes reindexing safe: without it, a second run
    would leave orphaned chunks from the first still sitting in the index.
    """
    async with get_pool().acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                "DELETE FROM document_chunks WHERE document_id = $1", UUID(document_id)
            )
            rows = await conn.fetch(
                """
                INSERT INTO document_chunks
                       (document_id, chunk_index, content, token_estimate, page)
                SELECT $1, idx - 1, content, token_estimate, page
                  FROM unnest($2::text[], $3::int[], $4::int[])
                       WITH ORDINALITY AS t(content, token_estimate, page, idx)
                RETURNING id, chunk_index, content, token_estimate, page
                """,
                UUID(document_id),
                [c.content for c in chunks],
                [estimate_tokens(c.content) for c in chunks],
                [c.page for c in chunks],
            )
    return [_row_to_dict(r) for r in rows]


async def save_embeddings(pairs: list[tuple[int, list[float]]]) -> None:
    """Attach each vector to the chunk it describes."""
    async with get_pool().acquire() as conn:
        await conn.executemany(
            "UPDATE document_chunks SET embedding = $2 WHERE id = $1", pairs
        )


async def get_chunks_for_documents(document_ids: list[str]) -> list[dict]:
    """
    Every embedded chunk of the given documents - the haystack for one search.

    Chunks whose embedding is NULL are filtered out in SQL: those belong to a
    document that failed partway, and a row with no vector cannot be scored.
    """
    if not document_ids:
        return []

    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT c.id, c.document_id, c.chunk_index, c.content, c.page,
                   c.token_estimate, c.embedding, d.filename
              FROM document_chunks c
              JOIN documents d ON d.id = c.document_id
             WHERE c.document_id = ANY($1::uuid[])
               AND c.embedding IS NOT NULL
             ORDER BY c.document_id, c.chunk_index
            """,
            [UUID(d) for d in document_ids],
        )
    return [_row_to_dict(r) for r in rows]


async def get_chunk_texts(document_id: str) -> list[dict]:
    """A document's chunks, for reindexing without re-reading the file."""
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, chunk_index, content, token_estimate, page
              FROM document_chunks WHERE document_id = $1 ORDER BY chunk_index
            """,
            UUID(document_id),
        )
    return [_row_to_dict(r) for r in rows]


# ------------------------------------------------------------------
#  Which documents a chat can see
# ------------------------------------------------------------------

async def get_session_document_ids(session_id: str) -> list[str]:
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT document_id FROM session_documents WHERE session_id = $1",
            UUID(session_id),
        )
    return [str(r["document_id"]) for r in rows]


async def set_session_documents(session_id: str, document_ids: list[str]) -> list[str]:
    """
    Replace the whole attached set in one transaction.

    Taking the complete set rather than attaching and detaching one at a time
    makes this idempotent, and means rapid clicking in the UI cannot interleave
    two requests into a state nobody asked for. Last write wins, cleanly.
    """
    ids = [UUID(d) for d in dict.fromkeys(document_ids)]

    async with get_pool().acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                "DELETE FROM session_documents WHERE session_id = $1", UUID(session_id)
            )
            if ids:
                await conn.execute(
                    """
                    INSERT INTO session_documents (session_id, document_id)
                    SELECT $1, unnest($2::uuid[])
                    """,
                    UUID(session_id),
                    ids,
                )
    await invalidate_session(session_id)
    return [str(i) for i in ids]


async def list_attached_documents(session_id: str, status: str | None = None) -> list[dict]:
    """The documents this chat may search. Pass status='ready' before searching."""
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT d.id, d.filename, d.status, d.chunk_count
              FROM session_documents sd
              JOIN documents d ON d.id = sd.document_id
             WHERE sd.session_id = $1
               AND ($2::text IS NULL OR d.status = $2)
             ORDER BY d.filename
            """,
            UUID(session_id),
            status,
        )
    return [_row_to_dict(r) for r in rows]
