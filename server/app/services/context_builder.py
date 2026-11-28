"""
Context window management.

A model has no memory of its own. Every request must carry the whole
conversation, and every request has a token limit. This module turns
"all the messages ever stored for this session" into "the messages that
fit, arranged so the model behaves as if it remembers".

The payload we build always looks like this:

  [0] system  - who the assistant is                      (always sent)
  [1] system  - "summary of earlier conversation: ..."    (only once trimming started)
  [2] system  - excerpts from the user's documents        (only when some were retrieved)
  [3] user    - oldest message that still fits
      ...
  [n] user    - the newest message                        (always sent)

Older turns leave the window from the top, which is why they are summarised
into [1] first rather than simply dropped.
"""
from dataclasses import dataclass, field
from typing import Any

from app.config import config
from app.utils.tokens import (
    estimate_message_tokens,
    estimate_tokens,
    estimate_total_tokens,
)


@dataclass
class BuiltContext:
    payload: list[dict]       # messages to send, in order
    overflow: list[dict]      # stored messages that did NOT fit
    stats: dict[str, Any]     # numbers for the UI's context meter
    # The retrieved passages that actually made it into the payload. The UI
    # cites THIS list, not everything retrieval found - otherwise "[2]" in a
    # reply could point at an excerpt the model was never shown.
    retrieved_used: list[dict] = field(default_factory=list)


def _summary_message(summary: str) -> dict:
    """Wrap a stored summary in a system message the model can use."""
    return {
        "role": "system",
        "content": (
            "Summary of earlier parts of this conversation, which have been "
            f"condensed to save space:\n\n{summary}"
        ),
    }


RETRIEVAL_INSTRUCTIONS = (
    "Excerpts from documents the user attached to this chat. They were found "
    "by searching those documents for the user's current question, so they may "
    "be incomplete or only partly relevant.\n"
    "Use them when they answer the question, and refer to them as [1], [2] and "
    "so on. If they do not contain the answer, say so plainly rather than "
    "guessing or filling the gap from general knowledge."
)


def _retrieval_message(chunks: list[dict]) -> dict:
    """Fold the retrieved excerpts into a single, citable system message."""
    blocks = []
    for number, chunk in enumerate(chunks, start=1):
        where = chunk.get("filename") or "document"
        if chunk.get("page"):
            where += f", page {chunk['page']}"
        blocks.append(f"[{number}] {where}\n{chunk['content']}")

    return {
        "role": "system",
        "content": RETRIEVAL_INSTRUCTIONS + "\n\n" + "\n\n".join(blocks),
    }


def _fit_retrieved(chunks: list[dict], cap: int) -> list[dict]:
    """
    Keep the best excerpts that fit inside retrieval's share of the budget.

    Chunks arrive best-first, so a greedy walk is already optimal ordering.
    Anything that does not fit is DROPPED rather than truncated: half an
    excerpt is worse than none, because the model cannot tell it was cut and
    will happily quote the severed half as if it were whole.
    """
    kept: list[dict] = []
    used = 0
    for chunk in chunks:
        # +20 covers the "[n] filename, page N" header we add above.
        cost = estimate_tokens(chunk["content"]) + 20
        if used + cost > cap:
            break
        kept.append(chunk)
        used += cost
    return kept


def build_context(
    session: dict,
    messages: list[dict],
    retrieved: list[dict] | None = None,
) -> BuiltContext:
    """Decide exactly what to send to the model for the next turn."""
    budget = config.context.token_budget

    system = {"role": "system", "content": config.system_prompt}

    # Messages already folded into the summary are never sent again.
    summarized_through = int(session.get("summarized_through_id") or 0)
    candidates = [m for m in messages if int(m["id"]) > summarized_through]

    # RETRIEVAL GETS A FIXED SHARE, NOT WHATEVER IS LEFT OVER.
    # Given the chance, a long document would fill the entire window and the
    # model would answer with flawless citations and no memory of the
    # conversation at all. A quarter of the budget for documents leaves three
    # quarters for the chat itself.
    retrieval_cap = min(
        config.rag.max_context_tokens,
        int(budget * config.rag.context_share),
    )
    kept_chunks = _fit_retrieved(retrieved or [], retrieval_cap)

    # Fixed cost: the system prompt, the summary if one exists, and the
    # retrieved excerpts. Counting them HERE is what makes the trimming below
    # honest - documents and history compete for the same budget.
    preamble = [system]
    if session.get("summary"):
        preamble.append(_summary_message(session["summary"]))
    if kept_chunks:
        preamble.append(_retrieval_message(kept_chunks))

    used = estimate_total_tokens(preamble)
    retrieval_tokens = estimate_message_tokens(preamble[-1]) if kept_chunks else 0

    # Walk from the NEWEST message backwards, keeping what fits. Recency wins:
    # the most relevant context is almost always the most recent.
    kept: list[dict] = []
    overflow: list[dict] = []

    for i in range(len(candidates) - 1, -1, -1):
        message = candidates[i]
        cost = estimate_message_tokens(message)

        # The newest few turns are non-negotiable - without them the reply
        # makes no sense at all, so they are kept even if that overshoots.
        is_protected = (len(candidates) - i) <= config.context.keep_recent_messages

        if used + cost <= budget or is_protected:
            kept.insert(0, message)
            used += cost
        else:
            # Everything from here down is older still, so it all overflows.
            overflow = candidates[: i + 1]
            break

    payload = preamble + [{"role": m["role"], "content": m["content"]} for m in kept]

    stats = {
        # How full the window is right now.
        "tokensUsed": used,
        "tokenBudget": budget,
        "percentUsed": min(100, round(used / budget * 100)) if budget else 0,
        # What the model can actually see.
        "messagesSent": len(kept),
        "messagesStored": len(messages),
        "messagesDropped": len(messages) - len(kept),
        "hasSummary": bool(session.get("summary")),
        # True when this turn needs compression before it is sent.
        "needsSummarization": len(overflow) > 0,
        "model": config.groq.model,
        # What the documents cost this turn.
        "retrievedChunks": len(kept_chunks),
        "retrievalTokens": retrieval_tokens,
        "retrievalBudget": retrieval_cap,
        "retrievalDropped": len(retrieved or []) - len(kept_chunks),
    }

    return BuiltContext(
        payload=payload,
        overflow=overflow,
        stats=stats,
        retrieved_used=kept_chunks,
    )
