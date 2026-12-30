"""Tests for validate_move against an in-memory data source."""

import pytest

from cinema_game_backend.agents.validation_agent import validate_move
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
    # The misspellings the source would match, as fuzzy matching does.
    return FakeLookup(
        titles={"Thor": [make_movie()]},
        casts={"10195": thor_cast},
        aliases={
            "Natalie Portmen": "Natalie Portman",
            "Kat Denings": "Kat Dennings",
            "Chris Hemswerth": "Chris Hemsworth",
        },
    )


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
        assert lookup.match_requests == [("268", ("Jack Nicholson", "Michael Keaton"))]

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
        assert [movie_id for movie_id, _ in lookup.match_requests] == ["1", "2"]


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


class TestTheSourceMatchesNames:
    """Who a typed name means in a cast is the source's to say (ADR 0011 §2)."""

    async def test_both_names_are_asked_about_in_one_request(self, lookup):
        await validate_move(
            lookup, "Chris Hemsworth", "Thor", "Natalie Portman", from_actor_id="1"
        )

        assert lookup.match_requests == [
            ("10195", ("Chris Hemsworth", "Natalie Portman"))
        ]

    async def test_the_anchored_person_is_found_among_people_of_one_name(self):
        lookup = FakeLookup(
            titles={"Bandits": [make_movie(title="Bandits", movie_id="500")]},
            casts={
                "500": [
                    Person(id="999", name="Chris Pine"),
                    Person(id="64", name="Chris Pine"),
                    Person(id="42", name="Cate Blanchett"),
                ]
            },
        )

        result = await validate_move(
            lookup, "Chris Pine", "Bandits", "Cate Blanchett", from_actor_id="64"
        )

        assert result.valid is True
        assert result.from_actor_name == "Chris Pine"
        assert result.to_actor_id == "42"

    async def test_a_name_the_source_does_not_match_is_not_found(self, lookup):
        """No fallback of the game's own: a nickname the source cannot match
        fails the move."""
        result = await validate_move(
            lookup, "Chris Hemsworth", "Thor", "Nat Portman", from_actor_id="1"
        )

        assert result.valid is False
        assert result.to_actor_found is False

    async def test_there_is_no_llm_to_pass(self, lookup):
        with pytest.raises(TypeError):
            await validate_move(
                lookup,
                "Chris Hemsworth",
                "Thor",
                "Natalie Portman",
                from_actor_id="1",
                llm=object(),
            )
