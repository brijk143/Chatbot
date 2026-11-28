"""
The only module that talks to Groq.

Everything else in the app deals in plain message lists and never needs to
know which provider is behind them - swap this file to change providers.

Groq serves an OpenAI-compatible API, so the request shape here is the
standard /chat/completions one.
"""
import json
from typing import AsyncIterator

import httpx

from app.config import config


class LLMError(RuntimeError):
    """A problem reported by Groq, already turned into plain English."""


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {config.groq.api_key}",
        "Content-Type": "application/json",
    }


def _to_error(status: int, body: str) -> LLMError:
    """Turn an error response into something readable."""
    detail = body
    try:
        parsed = json.loads(body)
        detail = parsed.get("error", {}).get("message") or body
    except (ValueError, AttributeError):
        pass

    if status == 401:
        return LLMError(
            "Groq rejected the API key (401). Check GROQ_API_KEY in .env - "
            "you can create a new one at https://console.groq.com/keys"
        )
    if status == 404:
        return LLMError(
            f"Groq does not serve the model '{config.groq.model}' (404). "
            "List what your key can use with:  python -m app.list_models"
        )
    if status == 413:
        return LLMError(
            "Request too large for Groq (413). Lower CONTEXT_TOKEN_BUDGET in .env."
        )
    if status == 429:
        return LLMError("Rate limited by Groq (429). Wait a moment and retry.")
    return LLMError(f"Groq error {status}: {detail}")


async def stream_chat_completion(
    messages: list[dict],
    model: str | None = None,
    max_tokens: int | None = None,
) -> AsyncIterator[str]:
    """
    Stream a reply, yielding text fragments as they arrive.

    If the caller stops consuming this generator - because the browser
    disconnected - httpx closes the upstream connection, so we stop paying
    for tokens nobody will read.
    """
    payload = {
        "model": model or config.groq.model,
        "messages": messages,
        "max_tokens": max_tokens or config.groq.max_output_tokens,
        "stream": True,
    }
    if config.groq.reasoning_effort:
        payload["reasoning_effort"] = config.groq.reasoning_effort

    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
        async with client.stream(
            "POST",
            f"{config.groq.base_url}/chat/completions",
            headers=_headers(),
            json=payload,
        ) as response:
            if response.status_code >= 400:
                body = (await response.aread()).decode("utf-8", "replace")
                raise _to_error(response.status_code, body)

            # Server-Sent Events arrive as lines; httpx hands us whole lines.
            async for line in response.aiter_lines():
                line = line.strip()
                if not line or line.startswith(":") or not line.startswith("data:"):
                    continue

                data = line[5:].strip()
                if data == "[DONE]":
                    return

                try:
                    chunk = json.loads(data)
                    delta = chunk.get("choices", [{}])[0].get("delta", {}).get("content")
                    if delta:
                        yield delta
                except (ValueError, IndexError, KeyError):
                    # A malformed chunk is not worth killing the stream over.
                    continue


async def complete_chat(
    messages: list[dict],
    model: str | None = None,
    max_tokens: int = 512,
) -> str:
    """
    Ask for a complete reply in one shot (no streaming).
    Used for summarising old turns and naming new sessions.
    """
    body = {
        "model": model or config.groq.model,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    if config.groq.reasoning_effort:
        body["reasoning_effort"] = config.groq.reasoning_effort

    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
        response = await client.post(
            f"{config.groq.base_url}/chat/completions",
            headers=_headers(),
            json=body,
        )

    if response.status_code >= 400:
        raise _to_error(response.status_code, response.text)

    data = response.json()
    return (data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()


async def list_models() -> list[dict]:
    """Every model this API key is allowed to use."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(f"{config.groq.base_url}/models", headers=_headers())

    if response.status_code >= 400:
        raise _to_error(response.status_code, response.text)

    return response.json().get("data", [])
