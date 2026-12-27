"""Where the game's IDs meet the TMDb client's IDs.

Every ID passed to or taken from the TMDb client goes through these two
functions and nowhere else. Today a game ID is the TMDb ID, so both return
their argument.
"""

from .models.ids import EntityId


def to_tmdb(entity_id: EntityId | None) -> int | None:
    """A game ID as the TMDb client's ID, or None for no ID."""
    return entity_id


def from_tmdb(tmdb_id: int) -> EntityId:
    """A TMDb ID as the game's ID."""
    return tmdb_id
