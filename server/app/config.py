"""
Central configuration.

Every setting is read from the .env file at the project root, and every
setting except the API key has a sensible default - so the app runs with
nothing but `GROQ_API_KEY` present.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# The .env file lives at the PROJECT ROOT, two levels above server/app,
# so point dotenv at it explicitly instead of relying on the working directory.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


def _int(name: str, fallback: int) -> int:
    """Read an env var as an int, falling back if it is missing or malformed."""
    try:
        return int(os.getenv(name, ""))
    except ValueError:
        return fallback


def _float(name: str, fallback: float) -> float:
    """Read an env var as a float, falling back if it is missing or malformed."""
    try:
        return float(os.getenv(name, ""))
    except ValueError:
        return fallback


def _path(name: str, fallback: str) -> Path:
    """
    Read an env var as a path, always anchored to the PROJECT ROOT.

    A relative path in .env means "relative to the project", not "relative to
    wherever you happened to run the server from" - otherwise `UPLOAD_DIR=
    data/uploads` would create server/data/uploads when started from server/,
    and a different directory again when started from the root.
    """
    raw = Path(os.getenv(name, "") or fallback)
    return raw if raw.is_absolute() else PROJECT_ROOT / raw


def _database_url() -> str:
    """
    The Postgres connection string, normalised for asyncpg.

    Hosted providers (Render, Heroku and others) hand out URLs beginning
    `postgres://`, which asyncpg does not recognise - it wants the longer
    `postgresql://`. Rewriting it here means you can paste the provider's
    string into .env unchanged and it simply works.
    """
    url = os.getenv("DATABASE_URL", "postgresql://localhost:5432/chatbot")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def _origins() -> list[str]:
    """
    Which browsers may call this API.

    Local development runs the Vite dev server on another port, so it needs
    CORS. A deployment that serves the built frontend from this same server
    does not - same origin, no preflight - but the setting is here for when
    the two are hosted separately.
    """
    extra = os.getenv("ALLOWED_ORIGINS", "")
    origins = [o.strip() for o in extra.split(",") if o.strip()]
    return ["http://localhost:5173", "http://127.0.0.1:5173", *origins]


@dataclass(frozen=True)
class GroqConfig:
    api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))

    # Groq speaks the OpenAI-compatible API.
    base_url: str = "https://api.groq.com/openai/v1"

    # The model that answers the user. Run `python -m app.list_models` to see
    # everything your key can use, then set GROQ_MODEL in .env to switch.
    model: str = field(
        default_factory=lambda: os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    )

    # A smaller, faster model is plenty for compressing old turns into a
    # summary and for naming new chats.
    summary_model: str = field(
        default_factory=lambda: os.getenv("SUMMARY_MODEL", "openai/gpt-oss-20b")
    )

    max_output_tokens: int = field(default_factory=lambda: _int("MAX_OUTPUT_TOKENS", 2048))

    # Models like gpt-oss "think" before answering, and that thinking is
    # charged against max_tokens while producing NO visible text. On "low"
    # it costs ~8-15 tokens instead of ~40, which keeps short replies
    # (chat titles especially) from being swallowed entirely by reasoning.
    # Set REASONING_EFFORT to an empty string to stop sending it at all.
    reasoning_effort: str = field(
        default_factory=lambda: os.getenv("REASONING_EFFORT", "low")
    )


@dataclass(frozen=True)
class ContextConfig:
    # How many tokens of conversation history we are willing to send.
    # Set below the model's real limit on purpose: it makes the trimming
    # and summarisation logic easy to observe while learning.
    token_budget: int = field(default_factory=lambda: _int("CONTEXT_TOKEN_BUDGET", 8000))

    # Newest N messages are always sent verbatim, never summarised.
    keep_recent_messages: int = field(default_factory=lambda: _int("KEEP_RECENT_MESSAGES", 4))


@dataclass(frozen=True)
class RagConfig:
    """
    Document search.

    Entirely optional. Without COHERE_API_KEY the chatbot works exactly as
    it did before - uploads are refused with a clear message, and chatting
    is untouched. RAG degrades like Redis, not like Postgres.
    """

    api_key: str = field(default_factory=lambda: os.getenv("COHERE_API_KEY", ""))
    base_url: str = "https://api.cohere.com/v2"

    # 1024 dimensions, and good at languages other than English.
    embed_model: str = field(
        default_factory=lambda: os.getenv("COHERE_EMBED_MODEL", "embed-multilingual-v3.0")
    )

    # --- chunking ------------------------------------------------
    # 1200 chars is about 300 tokens at our 4-chars-per-token estimate,
    # comfortably under the 512-token input limit of the embedding model.
    chunk_chars: int = field(default_factory=lambda: _int("RAG_CHUNK_CHARS", 1200))
    # The tail of each chunk is repeated at the head of the next, so a
    # sentence split across a boundary still appears whole somewhere.
    chunk_overlap_chars: int = field(default_factory=lambda: _int("RAG_CHUNK_OVERLAP", 200))
    # Drops page-number-only scraps that would otherwise pollute the index.
    min_chunk_chars: int = field(default_factory=lambda: _int("RAG_MIN_CHUNK_CHARS", 80))
    # Below this, a "document" has no usable text - almost always a scanned PDF.
    min_document_chars: int = field(default_factory=lambda: _int("RAG_MIN_DOC_CHARS", 40))

    # --- retrieval -----------------------------------------------
    top_k: int = field(default_factory=lambda: _int("RAG_TOP_K", 5))
    # A weak match is worse than no match: it fills the context window with
    # noise AND invites the model to cite something irrelevant.
    min_score: float = field(default_factory=lambda: _float("RAG_MIN_SCORE", 0.20))

    # Share of CONTEXT_TOKEN_BUDGET that documents may occupy. Capped on
    # purpose - without a ceiling a long document would fill the window and
    # the model would answer with perfect citations and no memory of the chat.
    context_share: float = field(default_factory=lambda: _float("RAG_CONTEXT_SHARE", 0.25))
    max_context_tokens: int = field(default_factory=lambda: _int("RAG_MAX_CONTEXT_TOKENS", 2500))

    # --- storage -------------------------------------------------
    upload_dir: Path = field(default_factory=lambda: _path("UPLOAD_DIR", "data/uploads"))
    max_upload_bytes: int = field(default_factory=lambda: _int("MAX_UPLOAD_BYTES", 10_000_000))

    # --- optional second pass ------------------------------------
    # A reranker reads the question and each candidate TOGETHER and scores
    # them properly, which beats raw vector distance. It costs one more API
    # round-trip BEFORE the first token streams, so it is off by default.
    rerank_enabled: bool = field(
        default_factory=lambda: os.getenv("RAG_RERANK", "false").lower() == "true"
    )
    rerank_model: str = field(
        default_factory=lambda: os.getenv("COHERE_RERANK_MODEL", "rerank-v3.5")
    )

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)


@dataclass(frozen=True)
class Config:
    port: int = field(default_factory=lambda: _int("PORT", 8787))
    groq: GroqConfig = field(default_factory=GroqConfig)
    context: ContextConfig = field(default_factory=ContextConfig)
    rag: RagConfig = field(default_factory=RagConfig)

    database_url: str = field(default_factory=lambda: _database_url())
    redis_url: str = field(
        default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379")
    )
    # How long a cached session stays hot before Postgres is consulted again.
    redis_ttl_seconds: int = field(default_factory=lambda: _int("REDIS_TTL_SECONDS", 3600))

    # Browsers allowed to call the API, beyond the Vite dev server.
    allowed_origins: list[str] = field(default_factory=_origins)

    # The built React app. When this directory exists the API also serves the
    # frontend, so a deployment is ONE service on ONE URL with no CORS at all.
    # Locally it does not exist, and Vite serves the frontend instead.
    client_dist: Path = field(default_factory=lambda: _path("CLIENT_DIST", "client/dist"))

    system_prompt: str = field(
        default_factory=lambda: os.getenv(
            "SYSTEM_PROMPT",
            "You are a helpful, friendly assistant with a good memory for the "
            "conversation so far. Answer clearly and concisely. If the conversation "
            "includes a summary of earlier messages, treat it as something you "
            "genuinely remember, not as a document you were handed.",
        )
    )


config = Config()


def assert_config() -> None:
    """Fail early, with a readable message, if the one required value is missing."""
    if not config.groq.api_key:
        raise RuntimeError(
            "Missing Groq API key.\n"
            "Add this line to the .env file at the project root:\n\n"
            "  GROQ_API_KEY=gsk_...\n\n"
            "Create one at https://console.groq.com/keys\n"
        )
