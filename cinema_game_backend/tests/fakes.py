"""An in-memory data source, in the game's own records (ADR 0010 §5)."""

import copy

from cinema_game_backend.models.ids import EntityId
from cinema_game_backend.sources.base import Movie, Person, Puzzle


class FakeLookup:
    """Answers each lookup from a table given up front, and records the casts asked for.

    How a source matches a typed name or title is the source's business, so the
    fake is told what each query returns; a query not in its table finds nothing.
    """

    def __init__(
        self,
        *,
        names: dict[str, list[Person]] | None = None,
        titles: dict[str, list[Movie]] | None = None,
        casts: dict[EntityId, list[Person]] | None = None,
    ) -> None:
        self.names = dict(names or {})
        self.titles = dict(titles or {})
        self.casts = dict(casts or {})
        self.cast_requests: list[EntityId] = []

    async def persons_named(self, name: str) -> list[Person]:
        return list(self.names.get(name, []))

    async def movies_titled(self, title: str) -> list[Movie]:
        return list(self.titles.get(title, []))

    async def cast(self, movie_id: EntityId) -> list[Person]:
        self.cast_requests.append(movie_id)
        return list(self.casts.get(movie_id, []))


class FakePuzzleMaker:
    """Poses the puzzle it was given, and records the difficulties asked for."""

    def __init__(self, puzzle: Puzzle) -> None:
        self.puzzle = puzzle
        self.difficulties: list[str] = []

    async def make_puzzle(self, difficulty: str) -> Puzzle:
        self.difficulties.append(difficulty)
        return copy.deepcopy(self.puzzle)
