"""The TMDb adapter for accepting moves."""

from art_graph.cinema_data_providers.tmdb.client import TMDbClient
from art_graph.cinema_data_providers.tmdb_models import Movie as TMDbMovie
from art_graph.cinema_data_providers.tmdb_models import Person as TMDbPerson

from ...models.ids import EntityId
from ...tmdb_ids import from_tmdb, to_tmdb
from ..base import Movie, Person


def _person(person: TMDbPerson) -> Person:
    return Person(
        id=from_tmdb(person.id), name=person.name, profile_url=person.profile_url
    )


def _movie(movie: TMDbMovie) -> Movie:
    return Movie(
        id=from_tmdb(movie.id),
        title=movie.title,
        year=movie.year,
        poster_url=movie.poster_url,
        backdrop_url=movie.backdrop_url,
    )


class TMDbLookup:
    """Answers the game's lookups from TMDb, through a (cached) TMDb client."""

    def __init__(self, client: TMDbClient) -> None:
        self.client = client

    async def persons_named(self, name: str) -> list[Person]:
        """TMDb's best match only: the client returns no more."""
        person = await self.client.search_person(name)
        return [] if person is None else [_person(person)]

    async def movies_titled(self, title: str) -> list[Movie]:
        return [_movie(movie) for movie in await self.client.search_movies(title)]

    async def cast(self, movie_id: EntityId) -> list[Person]:
        cast = await self.client.get_movie_cast(to_tmdb(movie_id))
        return [_person(member) for member in cast]
