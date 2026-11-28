"""
One conversational turn, start to finish.

This is the module to read first if you want to understand the whole app:

  1. store the user's message            (conversation history)
  2. load the full history               (Redis, else Postgres)
  2b. search the attached documents      (retrieval - the "R" in RAG)
  3. build a payload that fits           (context window)
  4. summarise anything that overflowed, then rebuild
  5. stream the reply back
  6. store the reply, and what it cited, so the next turn remembers it

Step 6 is what makes the bot context-aware. Without it, every turn would
start from nothing.
"""
from typing import AsyncIterator

from app.repositories.document_repository import list_attached_documents
from app.repositories.message_repository import add_message, get_messages
from app.repositories.session_repository import get_session, rename_session, touch_session
from app.services.context_builder import build_context
from app.services.groq_service import stream_chat_completion
from app.services.retrieval_service import retrieve_for_question
from app.services.summarization_service import generate_title, summarize_overflow

# How much of a cited passage to keep on the message. The UI only ever shows
# this much, and storing whole chunks would duplicate the document into the
# messages table on every single turn.
SOURCE_PREVIEW_CHARS = 600


class SessionNotFound(Exception):
    pass


async def run_chat_turn(session_id: str, content: str) -> AsyncIterator[tuple[str, dict]]:
    """
    Run a turn, yielding ("event name", payload) pairs as things happen.

    Yields:
      ("context", stats)          once, before generation starts
      ("sources", {"sources": …}) once, only when documents were quoted
      ("delta",   {"text": …})    for each fragment of the reply
      ("done",    {"message": …}) when the reply is stored
    """
    session = await get_session(session_id)
    if session is None:
        raise SessionNotFound(session_id)

    # 1. Persist the user's message FIRST, so a crash mid-reply doesn't lose it.
    await add_message(session_id, "user", content)

    # 2. Load the conversation history this reply must be aware of.
    history = await get_messages(session_id)
    current = session

    # 2b. Search the documents this chat is allowed to see.
    #
    #     ONCE. This costs an embedding call and a scan of every attached
    #     chunk, so it must never happen inside the build/rebuild below -
    #     the same results are reused there. With no documents attached it
    #     returns immediately without touching the network.
    retrieval = await retrieve_for_question(session_id, content)

    # 3. Fit history AND the retrieved excerpts into the context window.
    built = build_context(current, history, retrieved=retrieval.chunks)

    # 4. If the conversation outgrew the window, compress the old turns and
    #    rebuild - the summary takes their place at a fraction of the cost.
    #    The SAME excerpts go in again; we do not search twice.
    if built.overflow:
        current = await summarize_overflow(current, built.overflow)
        built = build_context(current, history, retrieved=retrieval.chunks)

    yield "context", {**built.stats, **retrieval.stats}

    # Tell the browser which excerpts the answer is allowed to lean on.
    # built.retrieved_used, not retrieval.chunks: only what survived the
    # token budget was actually shown to the model.
    sources = [
        {
            "n": number,
            "documentId": chunk["documentId"],
            "filename": chunk["filename"],
            "page": chunk["page"],
            "chunkIndex": chunk["chunkIndex"],
            "score": round(chunk["score"], 4),
            "text": chunk["content"][:SOURCE_PREVIEW_CHARS],
        }
        for number, chunk in enumerate(built.retrieved_used, start=1)
    ]
    if sources:
        yield "sources", {"sources": sources}

    # 5. Stream the reply, accumulating it as we go.
    reply = ""
    async for delta in stream_chat_completion(built.payload):
        reply += delta
        yield "delta", {"text": delta}

    # 6. Remember what was said. This is the whole point.
    assistant_message = None
    if reply.strip():
        # The citations are stored WITH the reply, so scrolling back to it
        # months later still shows where the answer came from.
        assistant_message = await add_message(
            session_id, "assistant", reply, sources=sources or None
        )

    await touch_session(session_id)

    # Give a brand-new chat a real name once it has something to be named after.
    if len(history) <= 1 and current.get("title") == "New chat":
        await rename_session(session_id, await generate_title(content))

    yield "done", {"message": assistant_message}


async def inspect_context(session_id: str) -> dict:
    """
    What the model would be sent right now, without sending it.
    Powers the "inspect context" panel in the UI.
    """
    session = await get_session(session_id)
    if session is None:
        raise SessionNotFound(session_id)

    history = await get_messages(session_id)

    # Deliberately NOT retrieving here. Opening the inspector should be free;
    # if it searched, merely looking at the panel would cost an API call and
    # the panel would show excerpts for a question that was never asked.
    built = build_context(session, history)

    # How many documents this chat COULD search, which is a database count
    # rather than a search - so the panel stays free to open.
    attached = await list_attached_documents(session_id, status="ready")

    return {
        "payload": built.payload,
        "stats": {**built.stats, "documentsAttached": len(attached)},
        "summary": session.get("summary"),
    }
