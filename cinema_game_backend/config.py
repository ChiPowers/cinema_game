import asyncio
import logging
import os
from datetime import timedelta
from importlib.util import find_spec

from art_graph.cinema_data_providers.cache.cached_client import CachedTMDbClient
from art_graph.cinema_data_providers.cache.operations import purge_expired
from art_graph.cinema_data_providers.filters import MovieFilter
from art_graph.cinema_data_providers.tmdb.client import TMDbClient
from art_graph.cinema_data_providers.tmdb.config import TMDbConfig
from reusable_llm_provider.config import (
    create_anthropic_config,
    create_ollama_config,
    create_openai_config,
    create_vertex_config,
)
from reusable_llm_provider.providers import create_provider
from sqlalchemy import URL, Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from . import directories
from .env import load_cinema_game_env

load_cinema_game_env()

logger = logging.getLogger(__name__)

TMDB_API_KEY = os.getenv("TMDB_API_KEY", "")

NEXTAUTH_SECRET = os.getenv("NEXTAUTH_SECRET", "")
INTERNAL_SECRET = os.getenv("INTERNAL_SECRET", "")

# Comma-separated allowlist re-applied to the beta_users table on every
# startup, so a database that gets wiped (container rebuild, fresh volume,
# etc.) self-heals instead of silently locking everyone out.
BETA_SEED_EMAILS = [
    email.strip()
    for email in os.getenv("BETA_SEED_EMAILS", "").split(",")
    if email.strip()
]

# Full SQLAlchemy URL for the TMDb cache, e.g. postgresql://user:pass@host/db or
# sqlite:////abs/path/tmdb_cache.db. Takes precedence over TMDB_CACHE_PATH, which
# is kept as a SQLite-file shorthand so existing deployments keep working.
TMDB_CACHE_URL = os.getenv("TMDB_CACHE_URL", "").strip() or None
TMDB_CACHE_PATH = os.getenv("TMDB_CACHE_PATH")
TMDB_CACHE_DISABLE = os.getenv("TMDB_CACHE_DISABLE", "").lower() == "true"

# Arbitrary constant identifying the TMDb cache's schema-creation advisory lock
# (Postgres only). Distinct from database._INIT_LOCK_KEY so the two never wait
# on each other when the cache and the app share one database.
_TMDB_CACHE_INIT_LOCK_KEY = 0x746D6462  # "tmdb"

# How long cached TMDb data stays usable. TMDb's API terms forbid caching its
# data for longer than six months; older data is fetched again, and deleted
# from the cache at startup.
TMDB_CACHE_MAX_AGE = timedelta(days=90)

# How often a running instance deletes expired data, on top of the purge at
# startup. Startup alone is not enough: an instance that ran for more than
# three months without a restart would keep rows past TMDb's six-month limit.
TMDB_CACHE_PURGE_INTERVAL = timedelta(days=1)

TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/w500"
TMDB_BACKDROP_BASE = "https://image.tmdb.org/t/p/w1280"


def normalise_db_url(url: str) -> str:
    """Pin bare postgres:// / postgresql:// URLs to the psycopg (v3) driver.

    Hosts hand out the bare forms; SQLAlchemy rejects postgres:// and would
    resolve postgresql:// to psycopg2. Shared by the app DB and the TMDb cache
    so both engines use the driver we depend on.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def _cached_tmdb_client(config: TMDbConfig, engine: Engine) -> CachedTMDbClient:
    """Build the cached client, then delete expired data from the cache.

    CachedTMDbClient's constructor creates the cache tables, and drops and
    recreates them if an older art-graph wrote them. Neither is race-safe on
    Postgres: instances starting together during a rollout fail with
    DuplicateTable / a pg_type unique violation, or drop tables another has
    just created. So on Postgres, construction holds a transaction-scoped
    advisory lock (released at commit, or when the instance dies), as
    database.init_db does. The schema work runs on a second pooled connection;
    that is fine, the lock only has to keep other instances out until it has
    committed.

    The purge runs after the lock is released. It is safe alongside writers and
    other purges, so holding the lock would only keep other instances waiting.
    """
    if engine.dialect.name != "postgresql":
        client = CachedTMDbClient(config, engine=engine, max_age=TMDB_CACHE_MAX_AGE)
    else:
        with engine.begin() as conn:
            conn.execute(
                text("SELECT pg_advisory_xact_lock(:key)"),
                {"key": _TMDB_CACHE_INIT_LOCK_KEY},
            )
            client = CachedTMDbClient(config, engine=engine, max_age=TMDB_CACHE_MAX_AGE)
    purge_tmdb_cache(engine)
    return client


def purge_tmdb_cache(engine: Engine) -> None:
    """Delete expired data from the cache, logging rather than raising on a
    database error.

    Reads already ignore expired rows, so a failed purge is housekeeping that
    the next one retries; it must not stop the backend from starting.
    """
    try:
        deleted = purge_expired(engine, TMDB_CACHE_MAX_AGE)
    except SQLAlchemyError:
        logger.exception("Deleting expired TMDb cache rows failed")
        return
    logger.info("Deleted expired TMDb cache rows: %s", deleted)


async def purge_tmdb_cache_periodically(
    client: TMDbClient, interval: timedelta = TMDB_CACHE_PURGE_INTERVAL
) -> None:
    """Purge the cache every ``interval`` for as long as the app runs.

    Returns at once when the client has no cache. The purge runs in a worker
    thread so the event loop keeps serving requests.
    """
    if not isinstance(client, CachedTMDbClient):
        return
    while True:
        await asyncio.sleep(interval.total_seconds())
        await asyncio.to_thread(purge_tmdb_cache, client.engine)


def create_tmdb_client() -> TMDbClient:
    config = TMDbConfig(
        api_key=TMDB_API_KEY,
        image_base=TMDB_IMAGE_BASE,
        backdrop_base=TMDB_BACKDROP_BASE,
    )

    if TMDB_CACHE_DISABLE:
        return TMDbClient(config)
    elif TMDB_CACHE_URL:
        if TMDB_CACHE_PATH:
            logger.warning(
                "Both TMDB_CACHE_URL and TMDB_CACHE_PATH are set; using "
                "TMDB_CACHE_URL and ignoring TMDB_CACHE_PATH."
            )
        engine = create_engine(normalise_db_url(TMDB_CACHE_URL), pool_pre_ping=True)
        return _cached_tmdb_client(config, engine)
    elif TMDB_CACHE_PATH:
        # URL.create keeps the path verbatim; "sqlite:///" + path would parse a
        # "?" in it as the start of a query string and open another file.
        engine = create_engine(URL.create("sqlite", database=TMDB_CACHE_PATH))
        return _cached_tmdb_client(config, engine)
    else:
        raise RuntimeError(
            "TMDB_CACHE_URL (a database URL) or TMDB_CACHE_PATH (a SQLite file "
            "path) must be set for the TMDb cache, "
            "or set TMDB_CACHE_DISABLE=true to run without caching."
        )


DB_PATH = os.getenv("DB_PATH", directories.base("cinema_game.db"))

# Connection URL for the app database (games, beta_users). Production sets this
# to Postgres, e.g. postgresql://user:pass@host/dbname; unset (None) falls back
# to the SQLite file at DB_PATH so local runs and docker-compose need no new
# config. The fallback is built as a URL object in database.py rather than
# formatted here: a "?" in DB_PATH would otherwise be parsed as a query string.
DATABASE_URL = os.getenv("DATABASE_URL") or None


# Extra name == LLM_PROVIDER value == Docker build-arg value, deliberately.
_CONFIG_FACTORIES = {
    "anthropic": create_anthropic_config,
    "openai": create_openai_config,
    "vertex": create_vertex_config,
    "ollama": create_ollama_config,
}

# Vertex authenticates via Application Default Credentials (the Cloud Run
# runtime service account), so it needs no key -- only a project and region.
# Ollama is local and needs nothing.
_REQUIRED_ENV = {
    "anthropic": ("ANTHROPIC_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "vertex": ("VERTEX_PROJECT_ID", "VERTEX_LOCATION"),
    "ollama": (),
}

# Model names are provider-specific, so the variable is too. One global
# LLM_MODEL would let a Claude model name survive a switch to Vertex and fail
# at first call rather than at startup. Whether a model still EXISTS is not
# knowable locally -- only the provider knows -- but this makes the category
# error unrepresentable. Unset falls through to the library's DEFAULT_MODELS.
_MODEL_ENV = {
    "anthropic": "ANTHROPIC_MODEL",
    "openai": "OPENAI_MODEL",
    "vertex": "VERTEX_MODEL",
    "ollama": "OLLAMA_MODEL",
}

# One module per extra, checked with find_spec, which locates without
# executing. Importing the SDK costs ~773 ms and belongs off the cold-start
# path. Every extra ships a langchain package, so these are uniform top-level
# names -- no PEP 420 namespace ambiguity, which `google` would carry.
_BACKEND_MODULE = {
    "anthropic": "langchain_anthropic",
    "openai": "langchain_openai",
    "vertex": "langchain_google_genai",
    "ollama": "langchain_ollama",
}


def validate_llm_config() -> str:
    """Check everything knowable without importing a vendor SDK; return the name.

    Called from the application lifespan so a misconfigured deployment fails
    at rollout instead of serving games with nickname resolution silently
    disabled. Deliberately does NOT construct the provider: that costs ~773 ms
    of vendor import, and the LLM is a fallback most games never reach.

    Reads os.getenv at call time rather than using this module's constants,
    which are bound at import and cannot be monkeypatched by tests.
    """
    names = ", ".join(sorted(_CONFIG_FACTORIES))
    name = os.getenv("LLM_PROVIDER", "").strip().lower()
    if not name:
        raise RuntimeError(f"LLM_PROVIDER is not set. Set it to one of: {names}")

    if name not in _CONFIG_FACTORIES:
        raise RuntimeError(f"LLM_PROVIDER={name!r} is not one of: {names}")

    missing = [var for var in _REQUIRED_ENV[name] if not os.getenv(var)]
    if missing:
        raise RuntimeError(
            f"LLM_PROVIDER={name} requires {', '.join(missing)}, which is not set"
        )

    module = _BACKEND_MODULE[name]
    if find_spec(module) is None:
        raise RuntimeError(
            f"LLM_PROVIDER={name} but its backend is not installed "
            f"({module!r} not found). Install with --extras {name}."
        )

    return name


def create_llm_provider():
    """Construct the configured provider, or raise. Never returns None.

    Pays the vendor import, so it is called lazily on first use rather than
    at startup. Validation has already run in the lifespan by then; it runs
    again here because the functional tests call this directly.
    """
    name = validate_llm_config()
    config = _CONFIG_FACTORIES[name](model=os.getenv(_MODEL_ENV[name]) or None)
    return create_provider(config)


# Hops = number of actor→movie→actor steps.
# Easy: exactly 2 hops (no movie may repeat).
# Medium: 3–5 hops (random within range).
# Hard: 6–8 hops.
DIFFICULTY_HOPS = {
    "easy": (2, 2),
    "medium": (3, 5),
    "hard": (6, 8),
}

# When a title is shared by multiple films, validate_move walks TMDb search
# results in order looking for one whose cast contains both named actors,
# stopping at the first match. This caps how many candidates get walked so a
# pathological title can't trigger unbounded get_movie_cast calls (each a
# live TMDb request when caching is disabled).
MAX_MOVIE_SEARCH_CANDIDATES = 10

# Minimum TMDb popularity score for actors selected in puzzles.
# TMDb popularity is a daily trending score — even major stars typically score 5–20.
MIN_ACTOR_POPULARITY = {
    "easy": 8,
    "medium": 4,
    "hard": 1,
}

# Movie quality filters per difficulty. vote_count is the strongest signal for
# whether a film is widely recognised (see docs/tmdb_fields.md in artist-graph).
MOVIE_FILTERS = {
    "easy": MovieFilter(
        allowed_languages={"en"},
        min_vote_average=5.5,
        min_vote_count=500,
        min_popularity=5.0,
        excluded_genre_ids={99, 10770},
    ),
    "medium": MovieFilter(
        allowed_languages={"en"},
        min_vote_average=4.0,
        min_vote_count=100,
        min_popularity=3.0,
        excluded_genre_ids={99, 10770},
    ),
    "hard": MovieFilter(
        allowed_languages={"en"},
        min_vote_average=0.0,
        min_vote_count=20,
        min_popularity=0.0,
        excluded_genre_ids={99, 10770},
    ),
}
