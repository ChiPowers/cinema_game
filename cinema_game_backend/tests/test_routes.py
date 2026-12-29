from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from cinema_game_backend.dependencies import (
    get_llm,
    get_lookup,
    get_tmdb,
    require_auth,
)
from cinema_game_backend.main import app
from cinema_game_backend.models.game import ValidationResult
from cinema_game_backend.routes.game import _reached_end, _resolve_actor
from cinema_game_backend.sources.base import Person

from .fakes import FakeLookup

# --- Pure logic: _reached_end ---


class TestReachedEnd:
    def test_match_by_id(self):
        assert (
            _reached_end("1891", "Colin Firth", {"name": "Colin Firth", "id": "1891"})
            is True
        )

    def test_match_by_wikidata_id(self):
        assert (
            _reached_end("Q8016", "Colin Firth", {"name": "Colin Firth", "id": "Q8016"})
            is True
        )

    def test_legacy_integer_end_actor_id(self):
        """A game stored before string IDs holds its end actor's ID as an int."""
        assert (
            _reached_end("1891", "Sir Colin Firth", {"name": "Colin Firth", "id": 1891})
            is True
        )

    def test_match_by_name_fallback(self):
        assert (
            _reached_end(None, "Colin Firth", {"name": "Colin Firth", "id": "1891"})
            is True
        )

    def test_case_insensitive_name(self):
        assert (
            _reached_end(None, "colin firth", {"name": "Colin Firth", "id": None})
            is True
        )

    def test_whitespace_stripped(self):
        assert (
            _reached_end(None, "  Colin Firth  ", {"name": "Colin Firth", "id": None})
            is True
        )

    def test_no_match(self):
        assert (
            _reached_end("287", "Brad Pitt", {"name": "Colin Firth", "id": "1891"})
            is False
        )

    def test_no_id_falls_through_to_name(self):
        assert (
            _reached_end(None, "Brad Pitt", {"name": "Colin Firth", "id": None})
            is False
        )

    def test_different_id_same_name(self):
        """Name match wins even if one ID is missing."""
        assert (
            _reached_end(None, "Colin Firth", {"name": "Colin Firth", "id": "1891"})
            is True
        )

    def test_same_id_different_name(self):
        """ID match wins regardless of name."""
        assert (
            _reached_end(
                "1891", "Sir Colin Firth", {"name": "Colin Firth", "id": "1891"}
            )
            is True
        )


class TestResolveActor:
    async def test_found_returns_string_id(self):
        lookup = FakeLookup(names={"brad pitt": [Person(id="287", name="Brad Pitt")]})
        actor = await _resolve_actor(lookup, "brad pitt")
        assert actor["id"] == "287"
        assert actor["name"] == "Brad Pitt"

    async def test_found_takes_the_best_match(self):
        lookup = FakeLookup(
            names={
                "chris evans": [
                    Person(id="16828", name="Chris Evans"),
                    Person(id="1", name="Chris Evans"),
                ]
            }
        )
        actor = await _resolve_actor(lookup, "chris evans")
        assert actor["id"] == "16828"

    async def test_not_found_has_no_id(self):
        actor = await _resolve_actor(FakeLookup(), "Nobody")
        assert actor == {"name": "Nobody", "id": None, "profile_url": None}

    async def test_not_found_uses_fallback(self):
        actor = await _resolve_actor(FakeLookup(), "Nobody", fallback_id="287")
        assert actor["id"] == "287"


# --- FastAPI integration tests ---


def _mock_puzzle():
    return {
        "start_actor": {"name": "Brad Pitt", "id": 287, "profile_url": None},
        "end_actor": {"name": "Colin Firth", "id": 1891, "profile_url": None},
        "difficulty": "medium",
        "min_moves": 3,
        "known_solution": [
            {"type": "actor", "name": "Brad Pitt", "id": 287},
            {"type": "movie", "title": "12 Years a Slave", "id": 76203},
            {"type": "actor", "name": "Michael Fassbender", "id": 17288},
            {"type": "movie", "title": "X-Men: Apocalypse", "id": 246655},
            {"type": "actor", "name": "Nicholas Hoult", "id": 30614},
            {"type": "movie", "title": "A Single Man", "id": 24420},
            {"type": "actor", "name": "Colin Firth", "id": 1891},
        ],
    }


@pytest.fixture
def mock_tmdb():
    mock = MagicMock()
    app.dependency_overrides[get_tmdb] = lambda: mock
    yield mock
    app.dependency_overrides.pop(get_tmdb, None)


@pytest.fixture
def lookup():
    fake = FakeLookup()
    app.dependency_overrides[get_lookup] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_lookup, None)


@pytest.fixture(autouse=True)
def no_llm():
    """Route tests run without an LLM provider (fuzzy matching only)."""
    app.dependency_overrides[get_llm] = lambda: None
    yield
    app.dependency_overrides.pop(get_llm, None)


@pytest.fixture(autouse=True)
def bypass_auth():
    """Route tests bypass auth; auth is exercised in its own test module."""
    app.dependency_overrides[require_auth] = lambda: {
        "sub": "test-user",
        "email": "test@example.com",
    }
    yield
    app.dependency_overrides.pop(require_auth, None)


@pytest.fixture
def client(mock_tmdb, lookup):
    return TestClient(app)


class TestNewGame:
    def test_creates_game(self, client):
        with patch(
            "cinema_game_backend.routes.game.generate_puzzle",
            new_callable=AsyncMock,
            return_value=_mock_puzzle(),
        ):
            res = client.post("/game/new?difficulty=medium")

        assert res.status_code == 200
        data = res.json()
        assert "game_id" in data
        assert data["start_actor"]["name"] == "Brad Pitt"
        assert data["end_actor"]["name"] == "Colin Firth"
        assert data["difficulty"] == "medium"
        assert data["min_moves"] == 3

    def test_invalid_difficulty(self, client):
        res = client.post("/game/new?difficulty=impossible")
        assert res.status_code == 400

    def test_default_difficulty(self, client):
        with patch(
            "cinema_game_backend.routes.game.generate_puzzle",
            new_callable=AsyncMock,
            return_value=_mock_puzzle(),
        ):
            res = client.post("/game/new")

        assert res.status_code == 200
        assert res.json()["difficulty"] == "medium"


class TestGetGame:
    def test_get_existing_game(self, client):
        with patch(
            "cinema_game_backend.routes.game.generate_puzzle",
            new_callable=AsyncMock,
            return_value=_mock_puzzle(),
        ):
            create_res = client.post("/game/new?difficulty=medium")
        game_id = create_res.json()["game_id"]

        res = client.get(f"/game/{game_id}")
        assert res.status_code == 200
        data = res.json()
        assert data["id"] == game_id
        assert data["status"] == "in_progress"
        assert data["moves"] == []
        assert data["current_actor"]["name"] == "Brad Pitt"

    def test_get_nonexistent_game(self, client):
        res = client.get("/game/does-not-exist")
        assert res.status_code == 404


class TestMakeMove:
    def _create_game(self, client):
        with patch(
            "cinema_game_backend.routes.game.generate_puzzle",
            new_callable=AsyncMock,
            return_value=_mock_puzzle(),
        ):
            res = client.post("/game/new?difficulty=medium")
        return res.json()["game_id"]

    def test_valid_move(self, client, mock_tmdb):
        game_id = self._create_game(client)

        mock_validation = ValidationResult(
            valid=True,
            explanation="Both actors appear in 12 Years a Slave.",
            movie_id=76203,
            movie_title="12 Years a Slave",
            movie_year="2013",
            from_actor_found=True,
            to_actor_found=True,
            to_actor_name="Michael Fassbender",
            to_actor_id=17288,
        )

        with patch(
            "cinema_game_backend.routes.game.validate_move",
            new_callable=AsyncMock,
            return_value=mock_validation,
        ) as mock_validate:
            res = client.post(
                f"/game/{game_id}/move",
                json={"movie": "12 Years a Slave", "next_actor": "Michael Fassbender"},
            )

        assert res.status_code == 200
        data = res.json()
        assert data["valid"] is True
        assert data["game_status"] == "in_progress"
        assert data["current_actor"]["name"] == "Michael Fassbender"
        assert data["current_actor"]["id"] == "17288"
        assert data["movie_title"] == "12 Years a Slave"
        # from_actor is anchored by the current actor's TMDb id, not just name.
        assert mock_validate.call_args.kwargs["from_actor_id"] == "287"

    def test_invalid_move(self, client):
        game_id = self._create_game(client)

        mock_validation = ValidationResult(
            valid=False,
            explanation="Actor not found in cast.",
        )

        with patch(
            "cinema_game_backend.routes.game.validate_move",
            new_callable=AsyncMock,
            return_value=mock_validation,
        ):
            res = client.post(
                f"/game/{game_id}/move",
                json={"movie": "The Matrix", "next_actor": "Brad Pitt"},
            )

        assert res.status_code == 200
        data = res.json()
        assert data["valid"] is False
        assert data["game_status"] == "in_progress"
        assert data["current_actor"]["name"] == "Brad Pitt"  # unchanged

    def test_winning_move(self, client, mock_tmdb):
        game_id = self._create_game(client)

        mock_validation = ValidationResult(
            valid=True,
            explanation="Correct!",
            movie_id=24420,
            movie_title="A Single Man",
            movie_year="2009",
            from_actor_found=True,
            to_actor_found=True,
            to_actor_name="Colin Firth",
            to_actor_id=1891,
        )

        with patch(
            "cinema_game_backend.routes.game.validate_move",
            new_callable=AsyncMock,
            return_value=mock_validation,
        ):
            res = client.post(
                f"/game/{game_id}/move",
                json={"movie": "A Single Man", "next_actor": "Colin Firth"},
            )

        assert res.status_code == 200
        data = res.json()
        assert data["valid"] is True
        assert data["game_status"] == "won"

    def test_move_on_nonexistent_game(self, client):
        res = client.post(
            "/game/does-not-exist/move",
            json={"movie": "Test", "next_actor": "Test"},
        )
        assert res.status_code == 404

    def test_move_on_finished_game(self, client, mock_tmdb):
        game_id = self._create_game(client)

        # Win the game first
        mock_validation = ValidationResult(
            valid=True,
            explanation="Correct!",
            movie_id=1,
            movie_title="T",
            movie_year="2000",
            from_actor_found=True,
            to_actor_found=True,
            to_actor_name="Colin Firth",
            to_actor_id=1891,
        )

        with patch(
            "cinema_game_backend.routes.game.validate_move",
            new_callable=AsyncMock,
            return_value=mock_validation,
        ):
            client.post(
                f"/game/{game_id}/move",
                json={"movie": "X", "next_actor": "Colin Firth"},
            )

        # Try another move
        res = client.post(
            f"/game/{game_id}/move", json={"movie": "Y", "next_actor": "Z"}
        )
        assert res.status_code == 400

    def test_move_missing_fields(self, client):
        game_id = self._create_game(client)
        res = client.post(f"/game/{game_id}/move", json={"movie": "Test"})
        assert res.status_code == 422

    def test_invalid_move_increments_strikes(self, client):
        game_id = self._create_game(client)

        mock_validation = ValidationResult(valid=False, explanation="Not in cast.")

        with patch(
            "cinema_game_backend.routes.game.validate_move",
            new_callable=AsyncMock,
            return_value=mock_validation,
        ):
            res = client.post(
                f"/game/{game_id}/move",
                json={"movie": "Bad Movie", "next_actor": "Nobody"},
            )

        assert res.status_code == 200
        data = res.json()
        assert data["valid"] is False
        assert data["strikes"] == 1
        assert data["game_status"] == "in_progress"

    def test_three_strikes_loses_game(self, client):
        game_id = self._create_game(client)

        mock_validation = ValidationResult(valid=False, explanation="Not in cast.")

        with patch(
            "cinema_game_backend.routes.game.validate_move",
            new_callable=AsyncMock,
            return_value=mock_validation,
        ):
            for _ in range(3):
                res = client.post(
                    f"/game/{game_id}/move",
                    json={"movie": "Bad Movie", "next_actor": "Nobody"},
                )

        assert res.status_code == 200
        data = res.json()
        assert data["strikes"] == 3
        assert data["game_status"] == "lost"

    def test_move_rejected_after_loss(self, client):
        game_id = self._create_game(client)

        mock_validation = ValidationResult(valid=False, explanation="Nope.")

        with patch(
            "cinema_game_backend.routes.game.validate_move",
            new_callable=AsyncMock,
            return_value=mock_validation,
        ):
            for _ in range(3):
                client.post(
                    f"/game/{game_id}/move",
                    json={"movie": "Bad Movie", "next_actor": "Nobody"},
                )

        res = client.post(
            f"/game/{game_id}/move", json={"movie": "X", "next_actor": "Y"}
        )
        assert res.status_code == 400


class TestUndoMove:
    def _create_game_with_move(self, client, mock_tmdb):
        with patch(
            "cinema_game_backend.routes.game.generate_puzzle",
            new_callable=AsyncMock,
            return_value={
                "start_actor": {"name": "Brad Pitt", "id": 287, "profile_url": None},
                "end_actor": {"name": "Colin Firth", "id": 1891, "profile_url": None},
                "difficulty": "medium",
                "min_moves": 3,
                "known_solution": [
                    {"type": "actor", "name": "Brad Pitt", "id": 287},
                    {"type": "movie", "title": "12 Years a Slave", "id": 76203},
                    {"type": "actor", "name": "Michael Fassbender", "id": 17288},
                ],
            },
        ):
            res = client.post("/game/new?difficulty=medium")
        game_id = res.json()["game_id"]

        mock_validation = ValidationResult(
            valid=True,
            explanation="Both appear in 12 Years a Slave.",
            movie_id=76203,
            movie_title="12 Years a Slave",
            movie_year="2013",
            from_actor_found=True,
            to_actor_found=True,
            to_actor_name="Michael Fassbender",
            to_actor_id=17288,
        )

        with patch(
            "cinema_game_backend.routes.game.validate_move",
            new_callable=AsyncMock,
            return_value=mock_validation,
        ):
            client.post(
                f"/game/{game_id}/move",
                json={"movie": "12 Years a Slave", "next_actor": "Michael Fassbender"},
            )

        return game_id

    def test_undo_removes_last_move(self, client, mock_tmdb, lookup):
        game_id = self._create_game_with_move(client, mock_tmdb)
        lookup.names["Brad Pitt"] = [Person(id="287", name="Brad Pitt")]

        res = client.delete(f"/game/{game_id}/move")

        assert res.status_code == 200
        data = res.json()
        assert data["moves"] == []
        assert data["current_actor"]["name"] == "Brad Pitt"
        assert data["current_actor"]["id"] == "287"
        assert data["game_status"] == "in_progress"

    def test_undo_no_moves_returns_400(self, client):
        with patch(
            "cinema_game_backend.routes.game.generate_puzzle",
            new_callable=AsyncMock,
            return_value={
                "start_actor": {"name": "Brad Pitt", "id": 287, "profile_url": None},
                "end_actor": {"name": "Colin Firth", "id": 1891, "profile_url": None},
                "difficulty": "medium",
                "min_moves": 3,
                "known_solution": [{"type": "actor", "name": "Brad Pitt", "id": 287}],
            },
        ):
            res = client.post("/game/new?difficulty=medium")
        game_id = res.json()["game_id"]

        res = client.delete(f"/game/{game_id}/move")
        assert res.status_code == 400

    def test_undo_nonexistent_game(self, client):
        res = client.delete("/game/does-not-exist/move")
        assert res.status_code == 404


class TestHealthEndpoint:
    def test_health(self, client):
        res = client.get("/health")
        assert res.status_code == 200
        assert res.json() == {"status": "ok"}
