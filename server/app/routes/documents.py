"""
The document library.

Documents are GLOBAL: uploaded once, then any chat can be pointed at them.
Which chat sees which document is handled in routes/sessions.py.

The upload endpoint answers 202 Accepted rather than 200 OK, and that is the
important design decision here. Embedding a long PDF takes many seconds and
several API round-trips, so the work happens in the background and the
browser watches `status` on GET /api/documents until it reads ready or failed.
"""
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.config import config
from app.repositories.document_repository import (
    create_document,
    delete_document,
    find_ready_by_sha,
    get_document,
    list_documents,
    set_document_file,
)
from app.services.document_service import (
    FileTooLarge,
    ingest_document,
    reindex_document,
    save_upload,
)
from app.utils.document_parsers import ParseError, detect_kind

router = APIRouter(prefix="/api/documents", tags=["documents"])


class PasteBody(BaseModel):
    filename: str | None = None
    content: str


def _require_rag() -> None:
    """Fail with instructions rather than a mysterious 500."""
    if not config.rag.enabled:
        raise HTTPException(
            503,
            "Document search is off because COHERE_API_KEY is not set in .env. "
            "Create a key at https://dashboard.cohere.com/api-keys, add it, "
            "and restart the server.",
        )


@router.post("", status_code=202)
async def upload_document(
    background: BackgroundTasks,
    file: UploadFile = File(...),
) -> dict:
    """Accept a file and start ingesting it in the background."""
    _require_rag()

    filename = (file.filename or "untitled").strip()[:255]
    try:
        kind = detect_kind(filename)
    except ParseError as err:
        raise HTTPException(415, str(err)) from err

    document = await create_document(filename=filename, source_type=kind)

    # The file on disk is named by its UUID, never by what the user called it.
    # A filename is data, not a path: "../../.env" would otherwise escape the
    # uploads directory entirely.
    path = config.rag.upload_dir / f"{document['id']}{Path(filename).suffix.lower()}"

    try:
        size, digest = await save_upload(file, path, config.rag.max_upload_bytes)
    except FileTooLarge as err:
        await delete_document(document["id"])
        limit_mb = config.rag.max_upload_bytes // 1_000_000
        raise HTTPException(413, f"'{filename}' is larger than the {limit_mb} MB limit.") from err
    except Exception as err:
        await delete_document(document["id"])
        raise HTTPException(500, f"Could not save the upload: {err}") from err

    # The same bytes already embedded? Reuse that work instead of paying again.
    existing = await find_ready_by_sha(digest)
    if existing:
        await delete_document(document["id"])
        path.unlink(missing_ok=True)
        return existing

    await set_document_file(document["id"], str(path), size, digest)

    # Hand the task an ID, never the UploadFile - that stream is closed the
    # moment this response is sent.
    background.add_task(ingest_document, document["id"])
    return await get_document(document["id"])


@router.post("/paste", status_code=202)
async def paste_document(body: PasteBody, background: BackgroundTasks) -> dict:
    """Add a document by pasting text, with no file involved."""
    _require_rag()

    content = body.content.strip()
    if not content:
        raise HTTPException(400, "There is no text to add.")
    if len(content.encode("utf-8")) > config.rag.max_upload_bytes:
        limit_mb = config.rag.max_upload_bytes // 1_000_000
        raise HTTPException(413, f"That text is larger than the {limit_mb} MB limit.")

    filename = (body.filename or "Pasted text").strip()[:255]
    document = await create_document(filename=filename, source_type="paste")

    # Written out as a .txt so that ingestion has exactly one code path and
    # reindexing works the same way it does for an uploaded file.
    path = config.rag.upload_dir / f"{document['id']}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = content.encode("utf-8")
    path.write_bytes(raw)

    await set_document_file(document["id"], str(path), len(raw), None)

    background.add_task(ingest_document, document["id"])
    return await get_document(document["id"])


@router.get("")
async def get_documents() -> list[dict]:
    """The whole library. Polled while anything is still ingesting."""
    return await list_documents()


@router.get("/{document_id}")
async def get_one(document_id: str) -> dict:
    document = await get_document(document_id)
    if document is None:
        raise HTTPException(404, "Document not found")
    return document


@router.post("/{document_id}/reindex", status_code=202)
async def reindex(document_id: str, background: BackgroundTasks) -> dict:
    """Embed this document again - the fix for a rate-limited or interrupted run."""
    _require_rag()

    document = await get_document(document_id)
    if document is None:
        raise HTTPException(404, "Document not found")

    background.add_task(reindex_document, document_id)
    return document


@router.delete("/{document_id}", status_code=204)
async def remove(document_id: str) -> None:
    """Delete the document, its chunks and vectors (CASCADE), and its file."""
    stored_path = await delete_document(document_id)
    if stored_path:
        Path(stored_path).unlink(missing_ok=True)
