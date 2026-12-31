import pytest
from fastapi.testclient import TestClient

from cinema_game_backend.main import app
from cinema_game_backend.sources.http import HttpSource

SOURCE_URL = "https://source.example"


def _neutralise_startup(monkeypatch):
    """Everything the lifespan does besides choosing the source is neutralised.

    NEXTAUTH_SECRET and INTERNAL_SECRET are patched as module ATTRIBUTES, not
    as environment variables: config.py binds them to module constants at
    import time, so monkeypatch.setenv cannot reach them. The database calls
    otherwise read configuration that exists locally via secrets/.env and not
    in CI.
    """
    monkeypatch.setattr("cinema_game_backend.main.NEXTAUTH_SECRET", "test-secret")
    monkeypatch.setattr("cinema_game_backend.main.INTERNAL_SECRET", "test-internal")
    monkeypatch.setattr("cinema_game_backend.main.init_db", lambda: None)
    monkeypatch.setattr("cinema_game_backend.main.seed_beta_users", lambda *_: None)
    monkeypatch.delenv("K_SERVICE", raising=False)


def test_starts_without_an_llm_provider(monkeypatch):
    """No route uses an LLM (names are matched by the data source, ADR 0011
    section 2), so the app must start with no LLM provider configured."""
    _neutralise_startup(monkeypatch)
    monkeypatch.setenv("DATA_SOURCE_URL", SOURCE_URL)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200


def test_the_game_reaches_its_source_through_the_http_adapter(monkeypatch):
    _neutralise_startup(monkeypatch)
    monkeypatch.setenv("DATA_SOURCE_URL", SOURCE_URL)

    with TestClient(app):
        source = app.state.lookup
        assert isinstance(source, HttpSource)
        assert app.state.puzzle_maker is source
        assert source.url == SOURCE_URL
    assert source.client.is_closed


def test_startup_fails_without_a_data_source_url(monkeypatch):
    """The game has no source of its own: without the service, it must not
    start, rather than fail on the first puzzle."""
    _neutralise_startup(monkeypatch)
    monkeypatch.delenv("DATA_SOURCE_URL", raising=False)

    with pytest.raises(RuntimeError, match="DATA_SOURCE_URL"):
        with TestClient(app):
            pass
