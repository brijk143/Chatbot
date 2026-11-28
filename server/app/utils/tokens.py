"""
Token estimation.

Counting tokens exactly needs the model's own tokenizer, which we don't have
locally for Claude. The usual rule of thumb - about 4 characters per token for
English - is close enough to budget a context window, and we deliberately
round UP so we under-fill rather than overflow.
"""
import math
from typing import Iterable, Mapping

CHARS_PER_TOKEN = 4


def estimate_tokens(text: str | None) -> int:
    """Rough token count for a string."""
    if not text:
        return 0
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def estimate_message_tokens(message: Mapping) -> int:
    """
    Tokens for one chat message. The extra ~4 covers the role name and the
    structural wrapping every message carries on the wire.
    """
    return estimate_tokens(message.get("content")) + 4


def estimate_total_tokens(messages: Iterable[Mapping]) -> int:
    """Tokens for a whole list of messages."""
    return sum(estimate_message_tokens(m) for m in messages)
