"""
Convenience launcher so you can start the API with `python run.py`.

Equivalent to:
    uvicorn app.main:app --reload --port 8787

Auto-reload watches every source file and restarts on a change. That is
exactly what you want while writing code and exactly what you do not want
in production, where it wastes memory and can restart mid-request - so it
is off whenever RENDER (or any ENV=production) is set.
"""
import os

import uvicorn

from app.config import assert_config, config

# Render sets RENDER=true on every service it runs.
IS_PRODUCTION = bool(os.getenv("RENDER")) or os.getenv("ENV") == "production"

if __name__ == "__main__":
    try:
        assert_config()
    except RuntimeError as err:
        raise SystemExit(f"\n{err}")

    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        # Render injects PORT and expects the service to bind to it.
        port=config.port,
        reload=not IS_PRODUCTION,
    )
