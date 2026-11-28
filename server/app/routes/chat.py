"""
The streaming chat endpoint.

  POST /api/chat   { sessionId, content }  ->  text/event-stream

Events sent to the browser:
  context  - token usage and trimming stats, before generation starts
  delta    - the next fragment of the reply
  done     - the finished message row
  error    - something went wrong
"""
import asyncio
import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.services.chat_service import SessionNotFound, run_chat_turn

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatBody(BaseModel):
    sessionId: str
    content: str


def _sse(event: str, data: dict) -> str:
    """Format one named Server-Sent Event."""
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("")
async def post_chat(body: ChatBody) -> StreamingResponse:
    if not body.content.strip():
        raise HTTPException(status_code=400, detail="content must not be empty")

    async def event_stream():
        try:
            async for event, payload in run_chat_turn(body.sessionId, body.content.strip()):
                yield _sse(event, payload)
        except SessionNotFound:
            yield _sse("error", {"message": "Session not found"})
        except asyncio.CancelledError:
            # The browser went away mid-reply. Stopping here closes the
            # upstream Groq stream too, so we stop paying for it.
            raise
        except Exception as err:
            print(f"[chat] turn failed: {err}")
            yield _sse("error", {"message": str(err) or "Something went wrong"})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # don't let a proxy buffer the stream
        },
    )
