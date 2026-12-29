"""Where the game's string IDs meet the TMDb client's integer IDs.

The game stores and compares IDs as strings (ADR 0008). The TMDb client takes
and returns integers, so every crossing goes through these two functions, and
only the TMDb package calls them (ADR 0010).
"""

from ...models.ids import EntityId


def to_tmdb(entity_id: EntityId | None) -> int | None:
    """A game ID as the TMDb client's integer, or None for no ID.

    Raises ValueError for an ID that is not a TMDb ID, such as a Wikidata QID.
    """
    if entity_id is None:
        return None
    return int(entity_id)


def from_tmdb(tmdb_id: int) -> EntityId:
    """A TMDb integer ID as the game's string ID."""
    return str(tmdb_id)
