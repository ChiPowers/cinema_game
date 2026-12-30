"""An in-memory data source, in the game's own records (ADR 0010 §5)."""

import copy

from cinema_game_backend.models.ids import EntityId
from cinema_game_backend.sources.base import Movie, Person, Puzzle


class FakeLookup:
    """Answers each lookup from a table given up front, and records the cast
    matches asked for.

    How a source matches a typed name or title is the source's business, so the
    fake is told what each query returns; a query not in its table finds nothing.
    In a cast, a typed name means the members of that name, ignoring case, or of
    the name ``aliases`` gives for it.
    """

    def __init__(
        self,
        *,
        names: dict[str, list[Person]] | None = None,
        titles: dict[str, list[Movie]] | None = None,
        casts: dict[EntityId, list[Person]] | None = None,
        aliases: dict[str, str] | None = None,
    ) -> None:
        self.names = dict(names or {})
        self.titles = dict(titles or {})
        self.casts = dict(casts or {})
        self.aliases = dict(aliases or {})
        self.match_requests: list[tuple[EntityId, tuple[str, ...]]] = []

    async def persons_named(self, name: str) -> list[Person]:
        return list(self.names.get(name, []))

    async def movies_titled(self, title: str) -> list[Movie]:
        return list(self.titles.get(title, []))

    async def cast_members_named(
        self, movie_id: EntityId, names: list[str]
    ) -> dict[str, list[Person]]:
        self.match_requests.append((movie_id, tuple(names)))
        cast = self.casts.get(movie_id, [])
        return {
            typed: [
                member
                for member in cast
                if member.name.casefold()
                == self.aliases.get(typed, typed).strip().casefold()
            ]
            for typed in names
        }


class FakePuzzleMaker:
    """Poses the puzzle it was given, and records the difficulties asked for."""

    def __init__(self, puzzle: Puzzle) -> None:
        self.puzzle = puzzle
        self.difficulties: list[str] = []

    async def make_puzzle(self, difficulty: str) -> Puzzle:
        self.difficulties.append(difficulty)
        return copy.deepcopy(self.puzzle)
