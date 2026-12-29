"""Building the TMDb data source from the TMDB_* settings (ADR 0010).

One TMDb client, cached unless TMDB_CACHE_DISABLE is set, serves both the
lookup and the puzzle maker. This module and its neighbours are the only code
that imports the TMDb client's library.
"""

import logging
import os
from datetime import timedelta

from art_graph.cinema_data_providers.cache.cached_client import CachedTMDbClient
from art_graph.cinema_data_providers.cache.operations import purge_expired
from art_graph.cinema_data_providers.tmdb.client import TMDbClient
from art_graph.cinema_data_providers.tmdb.config import TMDbConfig
from sqlalchemy import URL, Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

# Importing config loads the game's environment before the settings below are
# read.
from ...config import normalise_db_url
from .lookup import TMDbLookup
from .puzzles import TMDbPuzzleMaker

logger = logging.getLogger(__name__)

TMDB_API_KEY = os.getenv("TMDB_API_KEY", "")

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

TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/w500"
TMDB_BACKDROP_BASE = "https://image.tmdb.org/t/p/w1280"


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
    # A failed purge must not stop the backend from starting. Reads already
    # ignore expired rows, so the only cost is that they stay stored until the
    # next successful purge.
    try:
        deleted = purge_expired(engine, TMDB_CACHE_MAX_AGE)
    except SQLAlchemyError:
        logger.exception("Could not purge expired TMDb cache rows")
    else:
        logger.info("Deleted expired TMDb cache rows: %s", deleted)
    return client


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


def create_tmdb_source() -> tuple[TMDbLookup, TMDbPuzzleMaker]:
    """The TMDb lookup and puzzle maker, sharing one client."""
    client = create_tmdb_client()
    return TMDbLookup(client), TMDbPuzzleMaker(client)
