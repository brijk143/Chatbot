"""
FastAPI application entry point.

Boot order matters:
  1. check the API key   - fail immediately if it's missing
  2. connect Postgres    - REQUIRED, it holds the history
  3. run migrations      - create tables on first run
  4. connect Redis       - OPTIONAL, warns and carries on if down
  5. prepare document search - OPTIONAL, disabled without COHERE_API_KEY

Run it with:
    uvicorn app.main:app --reload --port 8787
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.cache.redis_client import close_redis, connect_redis, is_cache_available
from app.config import assert_config, config
from app.db.pool import close_postgres, connect_postgres, run_migrations
from app.repositories.document_repository import sweep_stuck_documents
from app.routes.chat import router as chat_router
from app.routes.documents import router as documents_router
from app.routes.sessions import router as sessions_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Startup and shutdown, in one place."""
    assert_config()

    await connect_postgres()   # raises with instructions if Postgres is down
    await run_migrations()
    await connect_redis()      # never raises

    # Document search is optional in exactly the way Redis is: if the key is
    # absent the app runs normally and only uploads are refused.
    if config.rag.enabled:
        config.rag.upload_dir.mkdir(parents=True, exist_ok=True)

        # A document still mid-ingest when the process died would sit at
        # "embedding" forever, because the task that owned it is gone.
        stuck = await sweep_stuck_documents()
        if stuck:
            print(f"[rag] {stuck} document(s) interrupted by a restart - marked for reindex")
        print(f"[rag] ready -> {config.rag.embed_model}, files in {config.rag.upload_dir}")
    else:
        print("[rag] disabled - COHERE_API_KEY not set, document upload is off")

    print()
    print(f"  API    http://localhost:{config.port}")
    print(f"  Docs   http://localhost:{config.port}/docs")
    print(f"  Model  {config.groq.model}")
    print(f"  Budget {config.context.token_budget:,} context tokens")
    if config.rag.enabled:
        share = int(config.context.token_budget * config.rag.context_share)
        print(f"  Docs   {config.rag.embed_model}, up to {share:,} tokens per answer")
    print()

    yield

    # Close connections cleanly on shutdown.
    await close_postgres()
    await close_redis()


app = FastAPI(
    title="Context-Aware Chatbot",
    description="An LLM chatbot with conversation memory, backed by Postgres and Redis.",
    version="1.0.0",
    lifespan=lifespan,
)

# In development the Vite dev server runs on another port, so it needs CORS.
# In a deployment that serves the built frontend from here, requests are
# same-origin and this never comes into play.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(sessions_router)
app.include_router(chat_router)
app.include_router(documents_router)


@app.get("/api/health", tags=["health"])
async def health() -> dict:
    return {
        "ok": True,
        "model": config.groq.model,
        "postgres": "connected",
        "redis": "connected" if is_cache_available() else "unavailable (running without cache)",
        "contextTokenBudget": config.context.token_budget,
        "documentSearch": "enabled" if config.rag.enabled else "disabled (no COHERE_API_KEY)",
        "embedModel": config.rag.embed_model if config.rag.enabled else None,
    }


# ------------------------------------------------------------------
#  Serving the built frontend
#
#  If client/dist exists, this one server answers BOTH the API and the
#  web app - one URL, one deployment, and no CORS to configure.
#
#  Locally the directory is absent (it is git-ignored), so nothing is
#  mounted and Vite keeps serving the frontend on :5173 as before.
#
#  This mount is last on purpose. It catches every path the API routers
#  above did not claim, so /api/* always wins.
# ------------------------------------------------------------------
if config.client_dist.is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=config.client_dist / "assets"),
        name="assets",
    )

    _DIST = config.client_dist.resolve()
    _INDEX = _DIST / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_frontend(full_path: str):
        """
        Hand back index.html for anything that is not a real file.

        A single-page app owns its own routing, so a deep link must return
        the app rather than a 404 and let the browser sort it out.

        The resolve()-and-compare is not optional. A request for
        `../../.env` would otherwise walk straight out of the build
        directory and serve the API keys - the URL path is attacker input,
        so it is checked before anything is read from disk.
        """
        if full_path:
            candidate = (_DIST / full_path).resolve()
            if candidate.is_file() and candidate.is_relative_to(_DIST):
                return FileResponse(candidate)
        return FileResponse(_INDEX)

    print(f"[web] serving the frontend from {config.client_dist}")
else:
    print("[web] no client/dist - run the frontend with: cd client && npm run dev")
