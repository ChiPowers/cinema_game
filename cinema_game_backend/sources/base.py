"""The game's boundary with its data sources (ADR 0010).

The game does two things with a source. Accepting a move needs live lookups
across the whole scope: who goes by a typed name, which movies go by a typed
title, and whom a typed name means in a movie's cast. Matching what the player
typed is the source's (ADR 0011 §2); the game applies its rules to the answer.
Posing a puzzle needs a puzzle for a difficulty. Each is a protocol here, in
the game's own terms. A source's
adapter, under ``sources``, implements them; it is the only code that imports
the source's library, knows its IDs, or sees its models.
"""

from typing import Protocol, TypedDict, runtime_checkable

from pydantic import BaseModel, ConfigDict

from ..models.ids import EntityId


class Person(BaseModel):
    """A person as a source gives them to the game."""

    model_config = ConfigDict(frozen=True)

    id: EntityId
    name: str
    profile_url: str | None = None


class Movie(BaseModel):
    """A movie as a source gives it to the game."""

    model_config = ConfigDict(frozen=True)

    id: EntityId
    title: str
    year: str | None = None
    poster_url: str | None = None
    backdrop_url: str | None = None


@runtime_checkable
class Lookup(Protocol):
    """What the game asks a source to accept a move."""

    async def persons_named(self, name: str) -> list[Person]:
        """Persons who go by ``name``, best match first, as the source matches."""
        ...

    async def movies_titled(self, title: str) -> list[Movie]:
        """Movies that go by ``title``, best match first, as the source matches."""
        ...

    async def cast_members_named(
        self, movie_id: EntityId, names: list[str]
    ) -> dict[str, list[Person]]:
        """For each typed name, the members of a movie's cast it means, as the
        source matches: everyone of the matched name, so that two people of one
        name can be told apart by ID, or nobody."""
        ...


class PuzzleActor(TypedDict):
    """An end of a puzzle, as the game stores it."""

    name: str
    id: EntityId
    profile_url: str | None


class Puzzle(TypedDict):
    """A puzzle: its two ends and a known solution, as the game stores them."""

    start_actor: PuzzleActor
    end_actor: PuzzleActor
    difficulty: str
    min_moves: int
    known_solution: list[dict]


@runtime_checkable
class PuzzleMaker(Protocol):
    """What the game asks a source to pose a puzzle."""

    async def make_puzzle(self, difficulty: str) -> Puzzle:
        """A puzzle for ``difficulty``: easy, medium or hard."""
        ...


class SourceUnavailable(Exception):
    """The source cannot answer now: it is down, too slow, or refusing.

    The game answers 503, and the player can try again. Any other error from a
    source is a defect, and is not caught.
    """
