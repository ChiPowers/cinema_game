from fastapi.testclient import TestClient

from cinema_game_backend.main import app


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
