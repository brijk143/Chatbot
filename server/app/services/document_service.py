"""
Turning an uploaded file into something searchable.

The pipeline, which is the whole of "indexing" in RAG:

    bytes -> text -> chunks -> vectors -> Postgres -> status: ready

It runs as a BACKGROUND task because embedding is slow: a 40-page PDF is
roughly 120 chunks and several API round-trips. Doing that inside the upload
request would hold the connection open for a minute and time out on anything
large.

Running in the background has one consequence worth stating plainly: nothing
is listening to this coroutine. If it raises, the exception goes nowhere. So
the `documents.status` column is not a nicety - it is the ONLY channel by
which a failure can reach the person who uploaded the file.
"""
import asyncio
import hashlib
from pathlib import Path

from app.config import config
from app.repositories.document_repository import (
    get_chunk_texts,
    get_document,
    get_document_path,
    replace_chunks,
    save_embeddings,
    set_failed,
    set_ready,
    set_status,
)
from app.services.cohere_service import embed_documents
from app.utils.chunking import chunk_text
from app.utils.document_parsers import ParseError, extract_text


class FileTooLarge(Exception):
    pass


async def save_upload(file, path: Path, limit: int) -> tuple[int, str]:
    """
    Stream an upload to disk, counting bytes as they go.

    The size is measured, never taken from the Content-Length header - that
    is supplied by the client and a client can lie. Any failure unlinks the
    partial file rather than leaving a corpse in the uploads directory.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    size = 0
    digest = hashlib.sha256()
    try:
        with path.open("wb") as out:
            while chunk := await file.read(1_000_000):
                size += len(chunk)
                if size > limit:
                    raise FileTooLarge()
                digest.update(chunk)
                out.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise

    return size, digest.hexdigest()


async def ingest_document(document_id: str) -> None:
    """Parse, chunk, embed and store one document. Never raises."""
    try:
        document = await get_document(document_id)
        if document is None:
            return

        await set_status(document_id, "parsing")

        stored_path = await get_document_path(document_id)
        if not stored_path or not Path(stored_path).exists():
            raise ParseError("The uploaded file is missing from disk.")

        raw = Path(stored_path).read_bytes()

        # Pasted text is written to disk as a .txt on arrival, so from here
        # on it is simply a file like any other - one code path, not two.
        name = document["filename"] if document["source_type"] != "paste" else "pasted.txt"

        # Parsing a large PDF is seconds of solid CPU work. Off the event
        # loop it goes, or every other request stalls behind it.
        pages = await asyncio.to_thread(extract_text, name, raw)

        if sum(len(p.text.strip()) for p in pages) < config.rag.min_document_chars:
            raise ParseError("There is almost no text in this file to search.")

        pieces = chunk_text(pages)
        if not pieces:
            raise ParseError("This file produced no text long enough to be useful.")

        rows = await replace_chunks(document_id, pieces)

        await set_status(document_id, "embedding")
        vectors = await embed_documents([row["content"] for row in rows])
        await save_embeddings([(int(row["id"]), vec) for row, vec in zip(rows, vectors)])

        await set_ready(
            document_id,
            chunk_count=len(rows),
            token_estimate=sum(int(r["token_estimate"]) for r in rows),
        )
        print(f"[rag] {document['filename']} ready - {len(rows)} chunks")

    except ParseError as err:
        # Our own wording, safe to show the user.
        print(f"[rag] cannot read {document_id}: {err}")
        await set_failed(document_id, str(err))
    except Exception as err:
        print(f"[rag] ingest failed for {document_id}: {err}")
        await set_failed(document_id, f"Ingestion failed: {err}")


async def reindex_document(document_id: str) -> None:
    """
    Embed a document again from the chunks already in Postgres.

    Useful after a rate-limited run, or after changing the embedding model.
    It never re-reads the original file, so it works even if the upload was
    pasted text with nothing on disk.
    """
    try:
        rows = await get_chunk_texts(document_id)
        if not rows:
            # No chunks stored, so there is nothing to re-embed - start over.
            await ingest_document(document_id)
            return

        await set_status(document_id, "embedding")
        vectors = await embed_documents([row["content"] for row in rows])
        await save_embeddings([(int(row["id"]), vec) for row, vec in zip(rows, vectors)])

        await set_ready(
            document_id,
            chunk_count=len(rows),
            token_estimate=sum(int(r["token_estimate"]) for r in rows),
        )
        print(f"[rag] reindexed {document_id} - {len(rows)} chunks")
    except Exception as err:
        print(f"[rag] reindex failed for {document_id}: {err}")
        await set_failed(document_id, f"Reindex failed: {err}")
