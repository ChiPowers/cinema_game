from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

from .ids import EntityId


class Confidence(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"


class ValidationResult(BaseModel):
    valid: bool
    explanation: str
    confidence: Confidence = Confidence.high
    movie_id: EntityId | None = None
    movie_title: str | None = None
    movie_year: str | None = None
    poster_url: str | None = None
    backdrop_url: str | None = None
    from_actor_found: bool = False
    to_actor_found: bool = False
    from_actor_name: str | None = None
    to_actor_name: str | None = None
    to_actor_id: EntityId | None = None
    to_actor_profile_url: str | None = None


class Actor(BaseModel):
    name: str
    id: EntityId | None
    profile_url: str | None = None


class MovieStep(BaseModel):
    type: Literal["movie"]
    title: str
    id: EntityId
    year: str | None = None
    poster_url: str | None = None
    backdrop_url: str | None = None


class ActorStep(BaseModel):
    type: Literal["actor"]
    name: str
    id: EntityId
    profile_url: str | None = None


class Move(BaseModel):
    from_actor: str
    movie: str
    to_actor: str
    movie_id: EntityId | None = None
    movie_title: str | None = None
    movie_year: str | None = None
    poster_url: str | None = None
    backdrop_url: str | None = None
    from_actor_id: EntityId | None = None
    to_actor_id: EntityId | None = None


class GameState(BaseModel):
    id: str
    start_actor: Actor
    end_actor: Actor
    difficulty: str
    min_moves: int
    current_actor: Actor
    moves: list[Move]
    status: Literal["in_progress", "won", "lost"]
    strikes: int = 0
    created_at: str | None = None


class NewGameResponse(BaseModel):
    game_id: str
    start_actor: Actor
    end_actor: Actor
    difficulty: str
    min_moves: int


class MoveRequest(BaseModel):
    movie: str
    next_actor: str


class MoveResponse(BaseModel):
    valid: bool
    explanation: str
    movie_id: EntityId | None = None
    movie_title: str | None = None
    movie_year: str | None = None
    poster_url: str | None = None
    backdrop_url: str | None = None
    game_status: Literal["in_progress", "won", "lost"]
    current_actor: Actor
    strikes: int = 0


class UndoResponse(BaseModel):
    current_actor: Actor
    moves: list[Move]
    strikes: int
    game_status: Literal["in_progress", "won", "lost"]
