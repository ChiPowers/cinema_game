"""
Validation Agent: verifies that two actors both appeared in a named movie.

The data source matches what the player typed, titles and names alike
(ADR 0011 §2); the game applies its rules to the source's answers. No name is
ever sent to an LLM.
"""

from langsmith import traceable

from ..config import MAX_MOVIE_SEARCH_CANDIDATES
from ..models.game import Confidence, ValidationResult
from ..models.ids import EntityId
from ..sources.base import Lookup, Movie, Person


@traceable(run_type="tool", name="check_movie_candidate")
async def _check_candidate(
    lookup: Lookup,
    movie: Movie,
    from_actor: str,
    from_actor_id: EntityId | None,
    to_actor: str,
) -> tuple[Person | None, Person | None]:
    """Ask the source whom both typed names mean in a candidate movie's cast.

    from_actor is anchored by ID: of the people the source matches to the typed
    name, only the one with the anchored ID is accepted, since a cast member who
    merely shares a name is a different person. For to_actor, the first person
    the source matches is taken.
    """
    found = await lookup.cast_members_named(movie.id, [from_actor, to_actor])
    from_person = next(
        (p for p in found.get(from_actor, []) if p.id == from_actor_id), None
    )
    to_person = next(iter(found.get(to_actor, [])), None)
    return from_person, to_person


@traceable(run_type="chain", name="validate_move")
async def validate_move(
    lookup: Lookup,
    from_actor: str,
    movie_title: str,
    to_actor: str,
    *,
    from_actor_id: EntityId | None,
) -> ValidationResult:
    """
    Verify that from_actor and to_actor both appeared in a movie titled movie_title.

    1. Ask the data source for movies matching the title (the source does
       the title matching and ranks results by its own signal).
    2. Ask the source whom both typed names mean in the top-ranked
       candidate's cast first. from_actor is anchored by ID, not name: a cast
       member who merely shares from_actor's name is not accepted unless their
       id also matches.
    3. If a title is ambiguous (shared by multiple films) and the top-ranked
       candidate doesn't have both actors, walk the remaining candidates in
       the source's order, up to MAX_MOVIE_SEARCH_CANDIDATES, stopping at the
       first one that does.
    4. If none of the checked candidates have both actors, report the
       failure against the top-ranked candidate, as before.
    """
    candidates = await lookup.movies_titled(movie_title)
    if not candidates:
        return ValidationResult(
            valid=False,
            explanation=f"Movie '{movie_title}' not found on TMDb.",
            confidence=Confidence.high,
        )

    movie = candidates[0]
    from_person, to_person = await _check_candidate(
        lookup, movie, from_actor, from_actor_id, to_actor
    )

    if from_person is None or to_person is None:
        for candidate in candidates[1:MAX_MOVIE_SEARCH_CANDIDATES]:
            candidate_from, candidate_to = await _check_candidate(
                lookup, candidate, from_actor, from_actor_id, to_actor
            )
            if candidate_from is not None and candidate_to is not None:
                movie, from_person, to_person = candidate, candidate_from, candidate_to
                break

    valid = from_person is not None and to_person is not None

    if valid:
        explanation = (
            f"{from_person.name} and {to_person.name} "
            f"both appear in {movie.title} ({movie.year})."
        )
    else:
        missing = []
        if from_person is None:
            missing.append(from_actor)
        if to_person is None:
            missing.append(to_actor)
        explanation = (
            f"{' and '.join(missing)} not found in the cast of "
            f"{movie.title} ({movie.year})."
        )

    return ValidationResult(
        valid=valid,
        explanation=explanation,
        confidence=Confidence.high,
        movie_id=movie.id,
        movie_title=movie.title,
        movie_year=movie.year,
        poster_url=movie.poster_url,
        backdrop_url=movie.backdrop_url,
        from_actor_found=from_person is not None,
        to_actor_found=to_person is not None,
        from_actor_name=from_person.name if from_person else None,
        to_actor_name=to_person.name if to_person else None,
        to_actor_id=to_person.id if to_person else None,
        to_actor_profile_url=to_person.profile_url if to_person else None,
    )
