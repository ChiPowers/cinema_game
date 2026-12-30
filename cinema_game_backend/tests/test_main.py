from fastapi.testclient import TestClient

from cinema_game_backend.main import app
from cinema_game_backend.sources.http import HttpSource


def test_starts_without_an_llm_provider(monkeypatch):
    """No route uses an LLM (names are matched by the data source, ADR 0011
    section 2), so the app must start with no LLM provider configured.

    NEXTAUTH_SECRET and INTERNAL_SECRET are patched as module ATTRIBUTES, not
    as environment variables: config.py binds them to module constants at
    import time, so monkeypatch.setenv cannot reach them. Everything else the
    lifespan does is neutralised too, since it otherwise reads configuration
    that exists locally via secrets/.env and not in CI.
    """
    monkeypatch.setattr("cinema_game_backend.main.NEXTAUTH_SECRET", "test-secret")
    monkeypatch.setattr("cinema_game_backend.main.INTERNAL_SECRET", "test-internal")
    monkeypatch.setattr("cinema_game_backend.main.init_db", lambda: None)
    monkeypatch.setattr("cinema_game_backend.main.seed_beta_users", lambda *_: None)
    monkeypatch.setattr(
        "cinema_game_backend.main.create_tmdb_source", lambda: (object(), object())
    )
    monkeypatch.delenv("LLM_PROVIDER", raising=False)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200


def _neutralise_startup(monkeypatch):
    monkeypatch.setattr("cinema_game_backend.main.NEXTAUTH_SECRET", "test-secret")
    monkeypatch.setattr("cinema_game_backend.main.INTERNAL_SECRET", "test-internal")
    monkeypatch.setattr("cinema_game_backend.main.init_db", lambda: None)
    monkeypatch.setattr("cinema_game_backend.main.seed_beta_users", lambda *_: None)


def test_with_a_data_source_url_the_game_uses_the_http_adapter(monkeypatch):
    _neutralise_startup(monkeypatch)

    def no_tmdb():
        raise AssertionError("the in-process TMDb source was built")

    monkeypatch.setattr("cinema_game_backend.main.create_tmdb_source", no_tmdb)
    monkeypatch.setenv("DATA_SOURCE_URL", "https://source.example")
    monkeypatch.delenv("K_SERVICE", raising=False)

    with TestClient(app):
        source = app.state.lookup
        assert isinstance(source, HttpSource)
        assert app.state.puzzle_maker is source
        assert source.url == "https://source.example"
    assert source.client.is_closed


def test_without_a_data_source_url_the_game_uses_the_tmdb_source(monkeypatch):
    _neutralise_startup(monkeypatch)
    lookup, maker = object(), object()
    monkeypatch.setattr(
        "cinema_game_backend.main.create_tmdb_source", lambda: (lookup, maker)
    )
    monkeypatch.delenv("DATA_SOURCE_URL", raising=False)

    with TestClient(app):
        assert (app.state.lookup, app.state.puzzle_maker) == (lookup, maker)
