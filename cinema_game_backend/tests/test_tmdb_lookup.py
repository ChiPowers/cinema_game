"""The TMDb lookup adapter turns TMDb's answers into the game's records."""

from datetime import date
from unittest.mock import AsyncMock

import pytest
from art_graph.cinema_data_providers.tmdb_models import (
    CastMember,
)
from art_graph.cinema_data_providers.tmdb_models import Movie as TMDbMovie
from art_graph.cinema_data_providers.tmdb_models import Person as TMDbPerson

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


async def test_cast_asks_tmdb_by_integer_id_and_keeps_billing_order(client):
    client.get_movie_cast.return_value = [
        CastMember(id=2, name="Natalie Portman", order=1),
        CastMember(id=1, name="Chris Hemsworth", order=0, profile_path="/h.jpg"),
    ]
    cast = await TMDbLookup(client).cast("10195")
    client.get_movie_cast.assert_awaited_once_with(10195)
    assert [person.id for person in cast] == ["2", "1"]
    assert cast[1].name == "Chris Hemsworth"
    assert cast[1].profile_url is not None
