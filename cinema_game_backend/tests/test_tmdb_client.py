"""Building the TMDb client and its cache from the TMDB_* settings."""

import os
from types import SimpleNamespace

import pytest


class TestCreateTMDbSource:
    def test_lookup_and_puzzle_maker_share_one_client(self, monkeypatch):
        from cinema_game_backend.sources.base import Lookup, PuzzleMaker
        from cinema_game_backend.sources.tmdb import client as tmdb_client

        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_DISABLE", True)

        lookup, puzzle_maker = tmdb_client.create_tmdb_source()

        assert isinstance(lookup, Lookup)
        assert isinstance(puzzle_maker, PuzzleMaker)
        assert lookup.client is puzzle_maker.client


class TestCreateTmdbClient:
    def test_cache_path_is_used_verbatim(self, monkeypatch, tmp_path):
        # Formatted into "sqlite:///...", a "?" starts a query string, so the
        # path is cut short there and a different file is opened.
        from cinema_game_backend.sources.tmdb import client as tmdb_client

        cache_path = tmp_path / "tmdb?v=1.db"
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_DISABLE", False)
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_PATH", str(cache_path))

        tmdb_client.create_tmdb_client()

        assert cache_path.exists()
        assert [p.name for p in tmp_path.iterdir()] == [cache_path.name]

    def test_cache_url_sqlite(self, monkeypatch, tmp_path):
        from cinema_game_backend.sources.tmdb import client as tmdb_client

        db = tmp_path / "cache.db"
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_DISABLE", False)
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_PATH", None)
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_URL", f"sqlite:///{db}")

        tmdb_client.create_tmdb_client()

        assert db.exists()

    def test_cache_url_wins_over_path_and_fixes_postgres_scheme(self, monkeypatch):
        from cinema_game_backend.sources.tmdb import client as tmdb_client

        seen = []
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_DISABLE", False)
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_PATH", "/ignored.db")
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_URL", "postgres://u:p@h/db")
        fake_engine = SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))
        monkeypatch.setattr(
            tmdb_client,
            "create_engine",
            lambda url, **kw: seen.append(url) or fake_engine,
        )
        monkeypatch.setattr(
            tmdb_client,
            "CachedTMDbClient",
            lambda cfg, engine, **kw: ("client", engine),
        )
        monkeypatch.setattr(tmdb_client, "purge_expired", lambda engine, max_age: {})

        assert tmdb_client.create_tmdb_client() == ("client", fake_engine)
        assert seen == ["postgresql+psycopg://u:p@h/db"]

    def test_both_set_warns_that_path_is_ignored(self, monkeypatch, caplog, tmp_path):
        from cinema_game_backend.sources.tmdb import client as tmdb_client

        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_DISABLE", False)
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_PATH", str(tmp_path / "old.db"))
        monkeypatch.setattr(
            tmdb_client, "TMDB_CACHE_URL", f"sqlite:///{tmp_path}/new.db"
        )

        with caplog.at_level("WARNING"):
            tmdb_client.create_tmdb_client()

        assert "ignoring TMDB_CACHE_PATH" in caplog.text
        assert (tmp_path / "new.db").exists()
        assert not (tmp_path / "old.db").exists()

    @pytest.mark.parametrize("setting", ["TMDB_CACHE_PATH", "TMDB_CACHE_URL"])
    def test_cache_expires_within_tmdb_terms(self, monkeypatch, tmp_path, setting):
        from datetime import timedelta

        from cinema_game_backend.sources.tmdb import client as tmdb_client

        db = tmp_path / "cache.db"
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_DISABLE", False)
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_PATH", None)
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_URL", None)
        value = str(db) if setting == "TMDB_CACHE_PATH" else f"sqlite:///{db}"
        monkeypatch.setattr(tmdb_client, setting, value)

        client = tmdb_client.create_tmdb_client()

        try:
            # TMDb's terms forbid caching its data for longer than six months.
            assert client.max_age == tmdb_client.TMDB_CACHE_MAX_AGE
            assert tmdb_client.TMDB_CACHE_MAX_AGE <= timedelta(days=180)
        finally:
            client.engine.dispose()

    def test_failed_purge_does_not_stop_startup(self, monkeypatch, caplog, tmp_path):
        from sqlalchemy.exc import OperationalError

        from cinema_game_backend.sources.tmdb import client as tmdb_client

        def failing_purge(engine, max_age):
            raise OperationalError("DELETE", {}, Exception("lock timeout"))

        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_DISABLE", False)
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_URL", None)
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_PATH", str(tmp_path / "cache.db"))
        monkeypatch.setattr(tmdb_client, "purge_expired", failing_purge)

        with caplog.at_level("ERROR"):
            client = tmdb_client.create_tmdb_client()

        try:
            assert client.max_age == tmdb_client.TMDB_CACHE_MAX_AGE
            assert "Could not purge expired TMDb cache rows" in caplog.text
        finally:
            client.engine.dispose()

    def test_startup_purges_expired_rows(self, monkeypatch, tmp_path):
        from datetime import timedelta

        from art_graph.cinema_data_providers.cache.operations import (
            store_person_movies,
        )
        from art_graph.cinema_data_providers.cache.orm_models import (
            CreditRecord,
            MovieRecord,
            PersonRecord,
            utcnow,
        )
        from art_graph.cinema_data_providers.cache.schema import ensure_schema
        from art_graph.cinema_data_providers.tmdb_models import (
            MovieCreditRole,
            Person,
        )
        from sqlalchemy import create_engine, func, select, update
        from sqlalchemy.orm import Session

        from cinema_game_backend.sources.tmdb import client as tmdb_client

        db = tmp_path / "cache.db"
        engine = create_engine(f"sqlite:///{db}")
        ensure_schema(engine)
        expired = utcnow() - tmdb_client.TMDB_CACHE_MAX_AGE - timedelta(days=1)
        with Session(bind=engine) as session:
            store_person_movies(
                session,
                Person(id=1, name="Old Actor"),
                [MovieCreditRole(id=10, title="Old Movie")],
            )
            for model in (CreditRecord, MovieRecord, PersonRecord):
                session.execute(update(model).values(fetched_at=expired))
            session.commit()
        engine.dispose()

        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_DISABLE", False)
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_URL", None)
        monkeypatch.setattr(tmdb_client, "TMDB_CACHE_PATH", str(db))
        client = tmdb_client.create_tmdb_client()

        with Session(bind=client.engine) as session:
            for model in (CreditRecord, MovieRecord, PersonRecord):
                assert session.scalar(select(func.count()).select_from(model)) == 0

    def test_blank_cache_url_env_falls_back_to_path(self, monkeypatch):
        import importlib

        from cinema_game_backend.sources.tmdb import client as tmdb_client

        monkeypatch.setenv("TMDB_CACHE_URL", "   ")
        try:
            importlib.reload(tmdb_client)
            assert tmdb_client.TMDB_CACHE_URL is None
        finally:
            monkeypatch.delenv("TMDB_CACHE_URL")
            importlib.reload(tmdb_client)


_needs_postgres = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL", "").startswith("postgres"),
    reason="needs a real Postgres in TEST_DATABASE_URL",
)


@pytest.fixture
def postgres_cache_url(monkeypatch):
    """TEST_DATABASE_URL as the cache URL; refuses to touch a real cache."""
    from cinema_game_backend.sources.tmdb import client as tmdb_client

    url = os.environ["TEST_DATABASE_URL"]
    real = os.getenv("TMDB_CACHE_URL", "").strip()
    if real and tmdb_client.normalise_db_url(real) == tmdb_client.normalise_db_url(url):
        # These tests drop the cache tables; never let them near real data.
        pytest.exit(
            "TEST_DATABASE_URL must not be the TMDB_CACHE_URL: the test suite "
            "drops the cache tables.",
            returncode=2,
        )
    monkeypatch.setattr(tmdb_client, "TMDB_CACHE_DISABLE", False)
    monkeypatch.setattr(tmdb_client, "TMDB_CACHE_PATH", None)
    monkeypatch.setattr(tmdb_client, "TMDB_CACHE_URL", url)
    return url


@_needs_postgres
def test_concurrent_cache_init_is_safe(postgres_cache_url):
    """Instances starting together must not collide on the cache's DDL."""
    from concurrent.futures import ThreadPoolExecutor

    from art_graph.cinema_data_providers.cache.orm_models import Base
    from sqlalchemy import create_engine, inspect

    from cinema_game_backend.sources.tmdb import client as tmdb_client

    engine = create_engine(tmdb_client.normalise_db_url(postgres_cache_url))
    Base.metadata.drop_all(engine)

    def run(_):
        # Each "instance" builds its own engine, as separate processes would.
        tmdb_client.create_tmdb_client().engine.dispose()

    try:
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(run, range(8)))  # re-raises any worker failure
        assert {"person", "movie", "credit"} <= set(inspect(engine).get_table_names())
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@_needs_postgres
def test_cache_url_round_trips_on_postgres(postgres_cache_url):
    """TMDB_CACHE_URL alone points the cache at Postgres: schema + cache hit."""
    import asyncio
    import datetime

    from art_graph.cinema_data_providers.cache.operations import store_person_movies
    from art_graph.cinema_data_providers.cache.orm_models import Base
    from art_graph.cinema_data_providers.tmdb_models import MovieCreditRole, Person
    from sqlalchemy import inspect
    from sqlalchemy.orm import Session

    from cinema_game_backend.sources.tmdb import client as tmdb_client

    client = tmdb_client.create_tmdb_client()
    try:
        assert client.engine.dialect.name == "postgresql"
        assert {"person", "movie", "credit"} <= set(
            inspect(client.engine).get_table_names()
        )

        person = Person(id=1, name="Test Actor", popularity=9.0)
        movies = [
            MovieCreditRole(
                id=10,
                title="Test Movie",
                popularity=5.0,
                character="Lead",
                order=0,
                release_date=datetime.date(2000, 1, 1),
            )
        ]
        with Session(bind=client.engine) as session:
            store_person_movies(session, person, movies)
            session.commit()

        # trust_cache=True returns from the database without calling TMDb, so
        # this has no network dependency (and no API key) to pass.
        cached = asyncio.run(client.get_person_movies(1, trust_cache=True))
        assert [m.title for m in cached] == ["Test Movie"]
    finally:
        # Only the cache's own tables; the app tables belong to db_engine.
        Base.metadata.drop_all(client.engine)
        client.engine.dispose()
