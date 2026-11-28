"""
Finding the passages that answer a question.

This is the "R" in RAG, and it is smaller than it sounds:

    1. Turn the question into a vector      (one Cohere call)
    2. Load the vectors of every chunk the chat is allowed to see
    3. Score them all with one matrix multiply
    4. Keep the best few that clear a relevance floor

Step 3 is brute force - every candidate chunk is compared, every time. For
the few hundred to few thousand chunks a personal library holds, that is
both the fastest and the simplest thing to do; a specialised index only
starts paying for itself in the hundreds of thousands.

Nothing here may raise. A chatbot that refuses to answer because a search
backend hiccuped is worse than one that answers from the conversation and
says that is what it did.
"""
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from app.config import config
from app.repositories.document_repository import (
    get_chunks_for_documents,
    list_attached_documents,
)
from app.services.cohere_service import embed_query, rerank
from app.utils.vectors import cosine_scores, to_matrix


@dataclass
class Retrieval:
    chunks: list[dict] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


async def retrieve_for_question(session_id: str, question: str) -> Retrieval:
    """Search this chat's attached documents for passages worth quoting."""
    # Only a document that finished ingesting can be searched.
    documents = await list_attached_documents(session_id, status="ready")

    if not documents:
        # The ordinary case for a normal chat. No API call, nothing to pay for.
        return Retrieval(stats={
            "documentsAttached": 0,
            "retrievalStatus": "no documents attached",
        })

    try:
        rows = await get_chunks_for_documents([d["id"] for d in documents])
        if not rows:
            return Retrieval(stats={
                "documentsAttached": len(documents),
                "retrievalStatus": "attached documents have no embedded text",
            })

        query = np.asarray(await embed_query(question), dtype=np.float32)
        matrix = to_matrix([row["embedding"] for row in rows])

        # The entire search.
        scores = cosine_scores(matrix, query)

        # argsort runs smallest-first, so the best are at the END; take the
        # last N and flip them so the strongest match leads.
        #
        # When reranking is on we shortlist wider than we will keep, because
        # the reranker's job is to re-order candidates, not to find new ones.
        width = int(config.rag.top_k)
        if config.rag.rerank_enabled:
            width = min(len(rows), max(width * 4, 20))

        order = np.argsort(scores)[-width:][::-1]

        # THE RELEVANCE GATE IS ALWAYS COSINE.
        # Reranking only re-orders what survives here. Its scores sit on a
        # completely different scale - a genuinely relevant passage might
        # score 0.08 - so letting RAG_MIN_SCORE apply to them too would mean
        # the same setting silently meant two different things.
        hits = [
            {
                "chunkId": int(rows[i]["id"]),
                "documentId": str(rows[i]["document_id"]),
                "filename": rows[i]["filename"],
                "chunkIndex": int(rows[i]["chunk_index"]),
                "page": rows[i]["page"],
                "content": rows[i]["content"],
                "score": float(scores[i]),
            }
            for i in order
            if float(scores[i]) >= config.rag.min_score
        ]

        if not hits:
            best = float(scores[order[0]]) if len(order) else 0.0
            print(
                f"[rag] nothing cleared RAG_MIN_SCORE={config.rag.min_score} "
                f"(best was {best:.3f})"
            )
            return Retrieval(stats={
                "documentsAttached": len(documents),
                "retrievalStatus": "searched, nothing relevant enough",
            })

        if config.rag.rerank_enabled:
            hits = await _rerank(question, hits)

        kept = hits[: config.rag.top_k]

        return Retrieval(chunks=kept, stats={
            "documentsAttached": len(documents),
            "retrievalStatus": "searched",
            "rerankUsed": bool(config.rag.rerank_enabled),
        })

    except Exception as err:
        # Degrade to an ordinary chat rather than failing the turn.
        print(f"[rag] retrieval unavailable: {err}")
        return Retrieval(stats={
            "documentsAttached": len(documents),
            "retrievalStatus": f"unavailable ({err})",
        })


async def _rerank(question: str, hits: list[dict]) -> list[dict]:
    """
    Re-score the shortlist by reading question and passage together.

    Its scores are a relevance probability on its own scale, not a cosine
    similarity, so the caller has already applied the cosine relevance gate
    before we get here. A failure falls back to the vector ordering, which
    was perfectly usable - a better sort is not worth losing the turn over.
    """
    try:
        ranked = await rerank(question, [h["content"] for h in hits], config.rag.top_k)
    except Exception as err:
        print(f"[rag] rerank failed, keeping vector order: {err}")
        return hits
    return [{**hits[index], "score": float(score)} for index, score in ranked]
