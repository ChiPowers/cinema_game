import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ._version import __version__
from .config import (
    BETA_SEED_EMAILS,
    INTERNAL_SECRET,
    NEXTAUTH_SECRET,
)
from .database import init_db, seed_beta_users
from .routes.auth import router as auth_router
from .routes.game import router as game_router
from .sources.base import SourceUnavailable
from .sources.http import create_http_source
from .sources.tmdb.client import create_tmdb_source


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
    # With DATA_SOURCE_URL, the game reaches its source as a service (ADR
    # 0011); without it, through the in-process TMDb adapter, as before.
    url = os.getenv("DATA_SOURCE_URL")
    service = create_http_source(url) if url else None
    if service is not None:
        app.state.lookup = app.state.puzzle_maker = service
    else:
        app.state.lookup, app.state.puzzle_maker = create_tmdb_source()
    yield
    if service is not None:
        await service.aclose()


# Version comes from the installed package metadata rather than a literal, so
# the version advertised by /openapi.json cannot drift from pyproject.toml the
# way the previous hardcoded "2.0.0" did — it sat four patch releases behind.
app = FastAPI(title="Cinema Game API", version=__version__, lifespan=lifespan)


@app.exception_handler(SourceUnavailable)
async def source_unavailable(request: Request, error: SourceUnavailable):
    return JSONResponse(
        status_code=503,
        content={"detail": "The game's data source is unavailable; try again shortly."},
    )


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
