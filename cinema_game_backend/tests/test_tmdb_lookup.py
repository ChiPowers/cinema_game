"""The TMDb lookup adapter turns TMDb's answers into the game's records."""

from datetime import date
from unittest.mock import AsyncMock

import pytest
from tmdb_cinema_graph.tmdb_models import (
    CastMember,
)
from tmdb_cinema_graph.tmdb_models import Movie as TMDbMovie
from tmdb_cinema_graph.tmdb_models import Person as TMDbPerson

from cinema_game_backend.sources.base import Lookup, Movie, Person
from cinema_game_backend.sources.tmdb.lookup import TMDbLookup


@pytest.fixture
def client():
    return AsyncMock()


def test_is_a_lookup(client):
    assert isinstance(TMDbLookup(client), Lookup)


async def test_persons_named_gives_tmdbs_best_match(client):
    tmdb_person = TMDbPerson(id=287, name="Brad Pitt", profile_path="/pitt.jpg")
    client.search_person.return_value = tmdb_person
    persons = await TMDbLookup(client).persons_named("brad pitt")
    client.search_person.assert_awaited_once_with("brad pitt")
    assert persons == [
        Person(id="287", name="Brad Pitt", profile_url=tmdb_person.profile_url)
    ]
    assert persons[0].profile_url is not None


async def test_persons_named_gives_none_when_tmdb_finds_nobody(client):
    client.search_person.return_value = None
    assert await TMDbLookup(client).persons_named("nobody") == []


async def test_movies_titled_keeps_tmdbs_order(client):
    thor = TMDbMovie(
        id=10195,
        title="Thor",
        release_date=date(2011, 4, 21),
        poster_path="/thor.jpg",
        backdrop_path="/thor-wide.jpg",
    )
    other = TMDbMovie(id=1, title="Thor")
    client.search_movies.return_value = [thor, other]
    movies = await TMDbLookup(client).movies_titled("Thor")
    client.search_movies.assert_awaited_once_with("Thor")
    assert movies == [
        Movie(
            id="10195",
            title="Thor",
            year="2011",
            poster_url=thor.poster_url,
            backdrop_url=thor.backdrop_url,
        ),
        Movie(id="1", title="Thor"),
    ]


THOR_CAST = [
    CastMember(id=1, name="Chris Hemsworth", order=0, profile_path="/h.jpg"),
    CastMember(id=2, name="Natalie Portman", order=1),
    CastMember(id=3, name="Kat Dennings", order=2),
]


async def test_cast_members_named_asks_tmdb_once_by_integer_id(client):
    client.get_movie_cast.return_value = THOR_CAST

    await TMDbLookup(client).cast_members_named(
        "10195", ["Chris Hemsworth", "Natalie Portman"]
    )

    client.get_movie_cast.assert_awaited_once_with(10195)


async def test_cast_members_named_matches_each_typed_name(client):
    client.get_movie_cast.return_value = THOR_CAST

    found = await TMDbLookup(client).cast_members_named(
        "10195", ["chris hemsworth", "Kat Denings", "Leonardo DiCaprio"]
    )

    assert found["chris hemsworth"] == [
        Person(id="1", name="Chris Hemsworth", profile_url=THOR_CAST[0].profile_url)
    ]
    assert found["chris hemsworth"][0].profile_url is not None
    assert [p.name for p in found["Kat Denings"]] == ["Kat Dennings"]
    assert found["Leonardo DiCaprio"] == []


async def test_cast_members_named_gives_everyone_of_the_matched_name(client):
    """So that the game can tell two people of one name apart by ID."""
    client.get_movie_cast.return_value = [
        CastMember(id=999, name="Chris Pine", order=0),
        CastMember(id=64, name="Chris Pine", order=1),
        CastMember(id=42, name="Cate Blanchett", order=2),
    ]

    found = await TMDbLookup(client).cast_members_named("500", ["Chris Pine"])

    assert [p.id for p in found["Chris Pine"]] == ["999", "64"]
