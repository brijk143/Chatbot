"""
Compressing old turns so the conversation can continue indefinitely.

When messages fall out of the context window we do not throw them away -
we ask a cheap, fast model to fold them into a short written summary that
rides along at the top of every future request. The chatbot keeps the gist
of hour-old messages at a fraction of their token cost.

The original messages stay in Postgres forever; only what we SEND shrinks.
"""
from app.config import config
from app.repositories.session_repository import save_summary
from app.services.groq_service import complete_chat

SUMMARY_INSTRUCTIONS = """You compress chat history for an AI assistant.

Rewrite the conversation below as a dense third-person summary that preserves:
  - facts the user stated about themselves, their work, or their preferences
  - decisions reached, and anything the assistant promised or committed to
  - names, numbers, dates, file paths and other specifics
  - open questions that were never resolved

Drop pleasantries, restatements and filler. Write plain prose under 250 words.
Do not add anything that was not in the conversation."""


async def summarize_overflow(session: dict, overflow: list[dict]) -> dict:
    """
    Summarise overflowing messages and store the result on the session.
    Returns the updated session row (or the original one if this failed).
    """
    if not overflow:
        return session

    transcript = "\n\n".join(f"{m['role'].upper()}: {m['content']}" for m in overflow)

    # Summarising a summary keeps it from growing without bound: the previous
    # summary goes in as context and comes back out merged with the new turns.
    previous = (
        f"Summary of the conversation before this point:\n{session['summary']}\n\n"
        if session.get("summary")
        else ""
    )

    try:
        summary = await complete_chat(
            model=config.groq.summary_model,
            max_tokens=1200,
            messages=[
                {"role": "system", "content": SUMMARY_INSTRUCTIONS},
                {
                    "role": "user",
                    "content": f"{previous}New messages to fold into the summary:\n\n{transcript}",
                },
            ],
        )

        if not summary:
            return session

        # Remember how far the summary reaches so these are not re-sent.
        last_id = int(overflow[-1]["id"])
        updated = await save_summary(session["id"], summary, last_id)

        print(f"[context] summarised {len(overflow)} old message(s) for session {session['id']}")
        return updated or session
    except Exception as err:
        # A failed summary must not break the chat. Worst case the old messages
        # are simply dropped this turn and we try again on the next one.
        print(f"[context] summarisation failed: {err}")
        return session


async def generate_title(first_user_message: str) -> str:
    """Name a new chat from its first exchange, for the sidebar."""
    try:
        title = await complete_chat(
            model=config.groq.summary_model,
            # Reasoning models spend tokens thinking before they write, so a
            # 20-token ceiling would return an empty title every time.
            max_tokens=256,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Write a 3-5 word title for a chat that opens with this message. "
                        "Reply with the title only - no quotes, no punctuation at the end."
                    ),
                },
                {"role": "user", "content": first_user_message[:500]},
            ],
        )
        return title.strip("\"'")[:80] or "New chat"
    except Exception:
        # Falling back to a truncated message is better than failing the turn.
        return first_user_message[:40].strip() or "New chat"
