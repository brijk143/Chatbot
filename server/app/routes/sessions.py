"""
Session management endpoints.

  POST   /api/sessions              create a chat
  GET    /api/sessions              list chats (sidebar)
  GET    /api/sessions/{id}         one chat + its full history
  GET    /api/sessions/{id}/context what would be sent to the model
  PATCH  /api/sessions/{id}         rename
  DELETE /api/sessions/{id}/messages clear history, keep the chat
  DELETE /api/sessions/{id}         delete the chat

  GET    /api/sessions/{id}/documents  which documents this chat can search
  PUT    /api/sessions/{id}/documents  replace that set
"""
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from app.repositories.message_repository import clear_messages, get_messages
from app.repositories.session_repository import (
    create_session,
    delete_session,
    get_session,
    list_sessions,
    rename_session,
)
from app.repositories.document_repository import (
    get_session_document_ids,
    list_attached_documents,
    set_session_documents,
)
from app.services.chat_service import SessionNotFound, inspect_context

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


class CreateSessionBody(BaseModel):
    title: str | None = None


class RenameBody(BaseModel):
    title: str


class SessionDocumentsBody(BaseModel):
    documentIds: list[str]


@router.post("", status_code=201)
async def post_session(body: CreateSessionBody | None = None) -> dict:
    return await create_session(body.title if body else None)


@router.get("")
async def get_sessions() -> list[dict]:
    return await list_sessions()


@router.get("/{session_id}")
async def get_one(session_id: str) -> dict:
    session = await get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"session": session, "messages": await get_messages(session_id)}


@router.get("/{session_id}/context")
async def get_context(session_id: str) -> dict:
    try:
        return await inspect_context(session_id)
    except SessionNotFound:
        raise HTTPException(status_code=404, detail="Session not found")


@router.patch("/{session_id}")
async def patch_session(session_id: str, body: RenameBody) -> dict:
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")

    updated = await rename_session(session_id, title[:80])
    if updated is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return updated


@router.delete("/{session_id}/messages", status_code=204)
async def delete_history(session_id: str) -> Response:
    await clear_messages(session_id)
    return Response(status_code=204)


@router.delete("/{session_id}", status_code=204)
async def delete_one(session_id: str) -> Response:
    await delete_session(session_id)
    return Response(status_code=204)


# ------------------------------------------------------------------
#  Which documents this chat may search
#
#  Documents are a global library; attaching is per-chat. The PUT takes
#  the COMPLETE set rather than adding and removing one at a time, which
#  makes it idempotent - clicking checkboxes quickly cannot interleave two
#  requests into a state nobody asked for.
# ------------------------------------------------------------------

@router.get("/{session_id}/documents")
async def get_session_documents(session_id: str) -> dict:
    if await get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Session not found")

    return {
        "documentIds": await get_session_document_ids(session_id),
        "documents": await list_attached_documents(session_id),
    }


@router.put("/{session_id}/documents")
async def put_session_documents(session_id: str, body: SessionDocumentsBody) -> dict:
    if await get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Session not found")

    try:
        document_ids = await set_session_documents(session_id, body.documentIds)
    except ValueError as err:
        # A malformed UUID in the list.
        raise HTTPException(status_code=400, detail=f"Invalid document id: {err}") from err

    return {
        "documentIds": document_ids,
        "documents": await list_attached_documents(session_id),
    }
