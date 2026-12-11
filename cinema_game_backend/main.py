import asyncio
import os
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ._version import __version__
from .config import (
    BETA_SEED_EMAILS,
    INTERNAL_SECRET,
    NEXTAUTH_SECRET,
    create_tmdb_client,
    purge_tmdb_cache_periodically,
    validate_llm_config,
)
from .database import init_db, seed_beta_users
from .routes.auth import router as auth_router
from .routes.game import router as game_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not NEXTAUTH_SECRET:
        raise RuntimeError(
            "NEXTAUTH_SECRET environment variable is required but not set"
        )
    if not INTERNAL_SECRET:
        raise RuntimeError(
            "INTERNAL_SECRET environment variable is required but not set"
        )
    init_db()
    seed_beta_users(BETA_SEED_EMAILS)
    app.state.tmdb = create_tmdb_client()
    # Raises if LLM_PROVIDER is unset, unknown, its credentials are missing,
    # or its backend is not installed. A container that cannot resolve
    # nicknames must not start. The provider itself is built on first use --
    # importing it costs ~773 ms, and the LLM is a fallback most games never
    # reach, so it does not belong on the cold-start path.
    validate_llm_config()
    app.state.llm = None
    # Startup purged the cache once; keep purging while the app runs, so a
    # long-lived instance stays within TMDb's caching limit.
    purge_task = asyncio.create_task(purge_tmdb_cache_periodically(app.state.tmdb))
    try:
        yield
    finally:
        purge_task.cancel()
        with suppress(asyncio.CancelledError):
            await purge_task


# Version comes from the installed package metadata rather than a literal, so
# the version advertised by /openapi.json cannot drift from pyproject.toml the
# way the previous hardcoded "2.0.0" did — it sat four patch releases behind.
app = FastAPI(title="Cinema Game API", version=__version__, lifespan=lifespan)

ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:3001",
    "http://localhost:3002",
    os.getenv("FRONTEND_URL", ""),  # production Cloudflare URL
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o for o in ALLOWED_ORIGINS if o],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(game_router)
app.include_router(auth_router)


@app.get("/health")
def health():
    return {"status": "ok"}
