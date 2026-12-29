"""Tests for validate_move against an in-memory data source."""

from unittest.mock import create_autospec

import pytest
from reusable_llm_provider.providers import LLMProvider, LLMTransportError

from cinema_game_backend.agents.validation_agent import (
    NameMatchResult,
    _llm_name_match,
    validate_move,
)
from cinema_game_backend.sources.base import Movie, Person

from .fakes import FakeLookup


def make_movie(
    title="Thor",
    movie_id="10195",
    year="2011",
    poster_url="https://images.example/thor.jpg",
):
    return Movie(id=movie_id, title=title, year=year, poster_url=poster_url)


def make_cast(*names):
    return [Person(id=str(i + 1), name=n) for i, n in enumerate(names)]


@pytest.fixture
def thor_cast():
    return make_cast(
        "Chris Hemsworth",
        "Natalie Portman",
        "Tom Hiddleston",
        "Anthony Hopkins",
        "Kat Dennings",
        "Stellan Skarsgård",
        "Idris Elba",
        "Rene Russo",
    )


@pytest.fixture
def lookup(thor_cast):
    return FakeLookup(titles={"Thor": [make_movie()]}, casts={"10195": thor_cast})


class TestValidMove:
    async def test_both_actors_exact(self, lookup):
        result = await validate_move(
            lookup, "Chris Hemsworth", "Thor", "Natalie Portman", from_actor_id="1"
        )
        assert result.valid is True
        assert result.from_actor_found is True
        assert result.to_actor_found is True
        assert result.movie_id == "10195"
        assert result.movie_title == "Thor"

    async def test_minor_typo_accepted(self, lookup):
        result = await validate_move(
            lookup, "Chris Hemsworth", "Thor", "Natalie Portmen", from_actor_id="1"
        )
        assert result.valid is True
        assert result.to_actor_found is True


class TestInvalidMove:
    async def test_actor_not_in_cast(self, lookup):
        result = await validate_move(
            lookup, "Chris Hemsworth", "Thor", "Leonardo DiCaprio", from_actor_id="1"
        )
        assert result.valid is False
        assert result.from_actor_found is True
        assert result.to_actor_found is False
        assert "Leonardo DiCaprio" in result.explanation

    async def test_neither_actor_in_cast(self, lookup):
        result = await validate_move(
            lookup, "Brad Pitt", "Thor", "Leonardo DiCaprio", from_actor_id="999"
        )
        assert result.valid is False
        assert result.from_actor_found is False
        assert result.to_actor_found is False

    async def test_movie_not_found(self, lookup):
        result = await validate_move(
            lookup,
            "Chris Hemsworth",
            "Nonexistent Movie",
            "Natalie Portman",
            from_actor_id="1",
        )
        assert result.valid is False
        assert "not found" in result.explanation.lower()


class TestMisspelledFinalActor:
    """Regression tests for the bug where a misspelled final actor
    validates correctly but the game fails to detect completion."""

    async def test_misspelled_name_still_valid(self, lookup):
        # "Kat Denings" -> "Kat Dennings" (distance 1)
        result = await validate_move(
            lookup, "Chris Hemsworth", "Thor", "Kat Denings", from_actor_id="1"
        )
        assert result.valid is True
        assert result.to_actor_found is True

    async def test_explanation_uses_canonical_name(self, lookup):
        result = await validate_move(
            lookup, "Chris Hemsworth", "Thor", "Kat Denings", from_actor_id="1"
        )
        assert "Kat Dennings" in result.explanation

    async def test_to_actor_name_is_canonical(self, lookup):
        result = await validate_move(
            lookup, "Chris Hemsworth", "Thor", "Kat Denings", from_actor_id="1"
        )
        assert result.to_actor_name == "Kat Dennings"

    async def test_from_actor_name_is_canonical(self, lookup):
        result = await validate_move(
            lookup, "Chris Hemswerth", "Thor", "Kat Dennings", from_actor_id="1"
        )
        assert result.from_actor_name == "Chris Hemsworth"


class TestLLMFallback:
    """Tests for LLM fallback when fuzzy matching fails (e.g. nicknames)."""

    @pytest.fixture
    def apocalypse_now(self):
        return FakeLookup(
            titles={
                "Apocalypse Now": [
                    make_movie(
                        title="Apocalypse Now",
                        movie_id="28",
                        year="1979",
                        poster_url="https://images.example/apocalypse.jpg",
                    )
                ]
            },
            casts={
                "28": make_cast(
                    "Marlon Brando",
                    "Martin Sheen",
                    "Robert Duvall",
                    "Frederic Forrest",
                    "Sam Bottoms",
                    "Laurence Fishburne",
                    "Dennis Hopper",
                )
            },
        )

    @staticmethod
    def make_llm(matched_name):
        """A provider mock specced to the real LLMProvider contract.

        ``create_autospec`` means any call to a method the real provider
        does not define raises AttributeError, so this mock cannot keep
        passing if production drifts off the library's interface.
        ``invoke_structured`` contractually returns an instance of the
        caller's own ``output_model``, so the mock builds one rather than
        hardcoding a shape.
        """
        llm = create_autospec(LLMProvider, instance=True)
        llm.invoke_structured.side_effect = lambda prompt, output_model: output_model(
            matched_name=matched_name
        )
        return llm

    @pytest.fixture
    def mock_llm(self):
        return self.make_llm("Laurence Fishburne")

    async def test_nickname_resolved_by_llm(self, apocalypse_now, mock_llm):
        result = await validate_move(
            apocalypse_now,
            "Marlon Brando",
            "Apocalypse Now",
            "Larry Fishburne",
            from_actor_id="1",
            llm=mock_llm,
        )
        assert result.valid is True
        assert result.to_actor_found is True
        assert result.to_actor_name == "Laurence Fishburne"

    async def test_nickname_fails_without_llm(self, apocalypse_now):
        result = await validate_move(
            apocalypse_now,
            "Marlon Brando",
            "Apocalypse Now",
            "Larry Fishburne",
            from_actor_id="1",
        )
        assert result.valid is False
        assert result.to_actor_found is False

    async def test_llm_returns_null_match(self, apocalypse_now):
        llm = self.make_llm(None)
        result = await validate_move(
            apocalypse_now,
            "Marlon Brando",
            "Apocalypse Now",
            "Larry Fishburne",
            from_actor_id="1",
            llm=llm,
        )
        assert result.valid is False
        assert result.to_actor_found is False
        # The move must be rejected because the LLM was consulted and found
        # no match -- not because the call failed. Without this, the test
        # passes just as happily when the provider call raises.
        llm.invoke_structured.assert_called_once()
        _, output_model = llm.invoke_structured.call_args[0]
        assert output_model is NameMatchResult

    async def test_llm_exception_degrades_gracefully(self, apocalypse_now):
        """A real API timeout arrives from the library already wrapped as
        LLMGenerationError (see reusable_llm_provider's _wrap_errors), not as
        a raw exception -- so that is what this simulates. LLMTransportError is
        a subclass of LLMGenerationError, so raising it here still exercises
        the same handling path."""
        llm = create_autospec(LLMProvider, instance=True)
        llm.invoke_structured.side_effect = LLMTransportError(
            "anthropic", RuntimeError("API timeout")
        )
        result = await validate_move(
            apocalypse_now,
            "Marlon Brando",
            "Apocalypse Now",
            "Larry Fishburne",
            from_actor_id="1",
            llm=llm,
        )
        assert result.valid is False
        assert result.to_actor_found is False

    async def test_llm_not_called_when_fuzzy_matches(self, apocalypse_now, mock_llm):
        result = await validate_move(
            apocalypse_now,
            "Marlon Brando",
            "Apocalypse Now",
            "Laurence Fishburne",
            from_actor_id="1",
            llm=mock_llm,
        )
        assert result.valid is True
        mock_llm.invoke_structured.assert_not_called()


class TestMovieMetadata:
    async def test_result_includes_movie_metadata(self, lookup):
        result = await validate_move(
            lookup, "Chris Hemsworth", "Thor", "Natalie Portman", from_actor_id="1"
        )
        assert result.movie_id == "10195"
        assert result.movie_title == "Thor"
        assert result.movie_year == "2011"
        assert result.poster_url is not None


class TestAmbiguousTitle:
    """Regression tests for the bug where an ambiguous title (shared by
    multiple films) resolves against the wrong search result and a
    valid move is incorrectly rejected."""

    @pytest.fixture
    def ambiguous(self):
        return FakeLookup(
            titles={
                "Batman": [
                    make_movie(title="The Batman", movie_id="414906", year="2022"),
                    make_movie(title="Batman", movie_id="268", year="1989"),
                ]
            },
            casts={
                "414906": make_cast("Robert Pattinson", "Zoë Kravitz", "Paul Dano"),
                "268": make_cast("Michael Keaton", "Jack Nicholson", "Kim Basinger"),
            },
        )

    async def test_uses_second_candidate_when_first_lacks_actor_pair(self, ambiguous):
        result = await validate_move(
            ambiguous,
            "Jack Nicholson",
            "Batman",
            "Michael Keaton",
            from_actor_id="2",
        )
        assert result.valid is True
        assert result.movie_id == "268"
        assert result.movie_title == "Batman"
        assert result.movie_year == "1989"

    async def test_short_circuits_when_first_candidate_matches(self):
        lookup = FakeLookup(
            titles={
                "Batman": [
                    make_movie(title="Batman", movie_id="268", year="1989"),
                    make_movie(title="The Batman", movie_id="414906", year="2022"),
                ]
            },
            casts={
                "268": make_cast("Michael Keaton", "Jack Nicholson"),
                "414906": make_cast("Michael Keaton", "Jack Nicholson"),
            },
        )

        result = await validate_move(
            lookup, "Jack Nicholson", "Batman", "Michael Keaton", from_actor_id="2"
        )

        assert result.valid is True
        assert lookup.cast_requests == ["268"]

    async def test_no_candidate_matches_reports_failure_against_top_ranked(
        self, ambiguous
    ):
        result = await validate_move(
            ambiguous,
            "Jack Nicholson",
            "Batman",
            "Leonardo DiCaprio",
            from_actor_id="2",
        )
        assert result.valid is False
        assert result.movie_id == "414906"
        assert "The Batman" in result.explanation

    async def test_respects_max_candidates_cap(self, monkeypatch):
        monkeypatch.setattr(
            "cinema_game_backend.agents.validation_agent.MAX_MOVIE_SEARCH_CANDIDATES",
            2,
        )
        lookup = FakeLookup(
            titles={
                "Batman": [
                    make_movie(title="Batman", movie_id="1", year="2001"),
                    make_movie(title="Batman", movie_id="2", year="2002"),
                    make_movie(title="Batman", movie_id="3", year="2003"),
                ]
            },
            casts={
                "1": make_cast("Nobody Relevant"),
                "2": make_cast("Nobody Relevant"),
                "3": make_cast("Jack Nicholson", "Michael Keaton"),
            },
        )

        result = await validate_move(
            lookup, "Jack Nicholson", "Batman", "Michael Keaton", from_actor_id="1"
        )

        assert result.valid is False
        assert lookup.cast_requests == ["1", "2"]


class TestActorIdentityAnchor:
    """Regression tests for the bug where the chain is anchored by actor
    name rather than ID, so a cast member who merely shares a name
    with the anchored actor is silently accepted as a continuation of
    the chain."""

    async def test_homonym_cast_member_is_rejected_when_id_does_not_match(self):
        lookup = FakeLookup(
            titles={"Bandits": [make_movie(title="Bandits", movie_id="500")]},
            casts={
                "500": [
                    Person(id="999", name="Chris Pine"),  # homonym, wrong person
                    Person(id="42", name="Cate Blanchett"),
                ]
            },
        )

        result = await validate_move(
            lookup,
            from_actor="Chris Pine",
            movie_title="Bandits",
            to_actor="Cate Blanchett",
            from_actor_id="64",  # the actual anchored person's ID
        )

        assert result.valid is False
        assert result.from_actor_found is False

    async def test_to_actor_id_is_captured_from_cast_member(self, lookup):
        """The next actor's ID should come straight from the cast
        member validate_move matched, not require a separate lookup."""
        result = await validate_move(
            lookup, "Chris Hemsworth", "Thor", "Natalie Portman", from_actor_id="1"
        )

        assert result.valid is True
        assert result.to_actor_id == "2"


class TestLLMNameMatchErrorHandling:
    def test_generation_failure_degrades_to_none(self):
        """A transient provider failure must not break the game."""
        llm = create_autospec(LLMProvider, instance=True)
        llm.invoke_structured.side_effect = LLMTransportError("anthropic", Exception())
        assert _llm_name_match(llm, "bobby", ["Robert De Niro"]) is None

    def test_contract_drift_propagates(self):
        """Calling a method the provider does not have must not be silent."""
        llm = create_autospec(LLMProvider, instance=True)
        llm.invoke_structured.side_effect = AttributeError("invoke_json")
        with pytest.raises(AttributeError):
            _llm_name_match(llm, "bobby", ["Robert De Niro"])
