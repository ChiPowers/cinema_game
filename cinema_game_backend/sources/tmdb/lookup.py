"""The TMDb adapter for accepting moves."""

from tmdb_cinema_graph.tmdb.client import TMDbClient
from tmdb_cinema_graph.tmdb_models import Movie as TMDbMovie
from tmdb_cinema_graph.tmdb_models import Person as TMDbPerson

from ...models.ids import EntityId
from ..base import Movie, Person
from .ids import from_tmdb, to_tmdb
from .matching import find_actor_in_cast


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

    async def cast_members_named(
        self, movie_id: EntityId, names: list[str]
    ) -> dict[str, list[Person]]:
        """Fuzzy matching against the cast, as the TMDb service matches."""
        cast = await self.client.get_movie_cast(to_tmdb(movie_id))
        cast_names = [member.name for member in cast]
        found: dict[str, list[Person]] = {}
        for typed in names:
            match = find_actor_in_cast(typed, cast_names)
            found[typed] = (
                []
                if match is None
                else [_person(m) for m in cast if m.name == match.matched_name]
            )
        return found
