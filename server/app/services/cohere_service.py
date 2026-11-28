"""
The only module that talks to Cohere.

Groq, which answers the user, serves no embedding models - so the job of
turning text into vectors goes to a second provider. Everything outside
this file deals in plain lists of strings and lists of floats, and never
needs to know whose API produced them.

Two rules of Cohere's API are enforced here and nowhere else:

  1. BATCH CAP. One /v2/embed request accepts at most 96 texts. Send 97 and
     it is REJECTED, not truncated - so batching is mandatory, not a
     performance tweak.

  2. ASYMMETRIC input_type. The v3 models deliberately embed a DOCUMENT and
     a QUESTION differently, because "What were Q3 earnings?" and the
     paragraph that answers it do not look alike. Indexing must use
     "search_document"; searching must use "search_query". Swapping them
     does not raise an error - retrieval just quietly gets worse, which is
     the hardest kind of bug to notice.
"""
import asyncio
import json

import httpx

from app.config import config
from app.utils.vectors import normalise

# Cohere's hard limit. A fact about their API, not a preference, so it lives
# here rather than in config.py - making it tunable would only let someone
# set it to 100 and collect a 400.
MAX_TEXTS_PER_REQUEST = 96

_MAX_ATTEMPTS = 3


class EmbeddingError(RuntimeError):
    """A problem reported by Cohere, already turned into plain English."""


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {config.rag.api_key}",
        "Content-Type": "application/json",
    }


def _to_error(status: int, body: str) -> EmbeddingError:
    """Turn an error response into something readable."""
    detail = body
    try:
        detail = json.loads(body).get("message") or body
    except (ValueError, AttributeError):
        pass

    if status == 401:
        return EmbeddingError(
            "Cohere rejected the API key (401). Check COHERE_API_KEY in .env - "
            "you can create a new one at https://dashboard.cohere.com/api-keys"
        )
    if status == 404:
        return EmbeddingError(
            f"Cohere does not serve the model '{config.rag.embed_model}' (404). "
            "Check COHERE_EMBED_MODEL in .env."
        )
    if status == 429:
        return EmbeddingError(
            "Rate limited by Cohere (429). Wait a moment, then press Reindex."
        )
    return EmbeddingError(f"Cohere error {status}: {detail}")


async def _post(path: str, body: dict, timeout: float) -> dict:
    """One request, with retries for the failures that are worth retrying."""
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10.0)) as client:
            response = await client.post(
                f"{config.rag.base_url}{path}", headers=_headers(), json=body
            )

        if response.status_code < 400:
            return response.json()

        # A rate limit or a server hiccup is temporary. A bad key is not.
        retryable = response.status_code in (429, 500, 502, 503, 504)
        if retryable and attempt < _MAX_ATTEMPTS:
            await asyncio.sleep(2 ** attempt)   # 2s, then 4s
            continue

        raise _to_error(response.status_code, response.text)

    raise EmbeddingError(f"Cohere did not respond after {_MAX_ATTEMPTS} attempts")


async def _embed_all(texts: list[str], input_type: str) -> list[list[float]]:
    """Embed any number of texts by walking them 96 at a time, in order."""
    if not config.rag.api_key:
        raise EmbeddingError(
            "Document search is off: COHERE_API_KEY is not set in .env.\n"
            "Create a key at https://dashboard.cohere.com/api-keys"
        )

    clean = [text.strip() for text in texts]
    if any(not text for text in clean):
        raise EmbeddingError("Cannot embed an empty string")
    if not clean:
        return []

    vectors: list[list[float]] = []
    for start in range(0, len(clean), MAX_TEXTS_PER_REQUEST):
        batch = clean[start:start + MAX_TEXTS_PER_REQUEST]

        data = await _post(
            "/embed",
            {
                "model": config.rag.embed_model,
                "texts": batch,
                "input_type": input_type,
                "embedding_types": ["float"],
            },
            timeout=60.0,
        )
        # Response shape: {"embeddings": {"float": [[...1024 floats...], ...]}}
        returned = data.get("embeddings", {}).get("float")
        if returned is None:
            raise EmbeddingError(f"Unexpected response from Cohere: {str(data)[:200]}")

        # Normalising HERE, at the single door embeddings come through, is
        # what lets every comparison downstream be a plain dot product.
        vectors.extend(normalise(vector) for vector in returned)

        if len(clean) > MAX_TEXTS_PER_REQUEST:
            print(f"[cohere] embedded {len(vectors)}/{len(clean)} texts")

    # Vector i must describe text i. If that ever slipped, every search would
    # return confidently wrong passages forever, so refuse to continue.
    if len(vectors) != len(clean):
        raise EmbeddingError(
            f"Cohere returned {len(vectors)} vectors for {len(clean)} texts"
        )

    return vectors


async def embed_documents(texts: list[str]) -> list[list[float]]:
    """Embed chunks for INDEXING. Returns one normalised 1024-float vector each."""
    return await _embed_all(texts, "search_document")


async def embed_query(text: str) -> list[float]:
    """Embed a user's question for SEARCHING. Note the different input_type."""
    return (await _embed_all([text], "search_query"))[0]


# ---------------------------------------------------------------
#  Optional second pass: reranking
#
#  Vector search is fast and approximate - it compares a question to each
#  passage separately. A reranker reads the question and a passage TOGETHER
#  and scores how well one answers the other, which is more accurate but
#  far more expensive, so it only runs on the handful of candidates that
#  vector search already shortlisted.
#
#  Off unless RAG_RERANK=true, because it adds a round-trip BEFORE the
#  first token appears - the latency a user feels most.
# ---------------------------------------------------------------
async def rerank(query: str, documents: list[str], top_n: int) -> list[tuple[int, float]]:
    """Returns [(index_into_documents, relevance_score), ...], best first."""
    if not documents:
        return []

    data = await _post(
        "/rerank",
        {
            "model": config.rag.rerank_model,
            "query": query,
            "documents": documents,
            "top_n": min(top_n, len(documents)),
        },
        timeout=30.0,
    )
    return [(item["index"], item["relevance_score"]) for item in data.get("results", [])]
