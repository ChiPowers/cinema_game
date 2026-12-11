"""Functional tests for the validation agent's LLM name-matching fallback.

These tests call the real provider named by LLM_PROVIDER. They use no TMDb
data: every name in them is made up and written here, so nothing fetched from
TMDb is ever sent to an LLM.
"""

from unittest.mock import AsyncMock

from art_graph.cinema_data_providers.tmdb_models import CastMember, Movie

from cinema_game_backend.agents.validation_agent import _resolve_actor, validate_move
from cinema_game_backend.matching import find_actor_in_cast

# A made-up cast. None of these people exist.
FICTIONAL_CAST = [
    "Marguerite Delacroix",
    "Laurence Okafor",
    "Theodora Vance",
    "Desmond Achterberg",
]

# A made-up movie for the stubbed TMDb client. No request reaches TMDb.
FICTIONAL_MOVIE = Movie(
    id=900001, title="The Lantern Keepers", release_date="1999-01-01"
)


class TestValidationAgentFunctional:
    """Test the validation agent's LLM fallback against a real provider."""

    def test_nickname_resolved_by_real_llm(self, llm):
        """A nickname beyond fuzzy matching's reach is resolved by the real LLM.

        "Larry" -> "Laurence" exceeds the Levenshtein <= 3 gate in
        find_actor_in_cast, so the name resolves only if the LLM fallback
        actually runs against a real provider. The unit tests mock the
        provider, so this is the only place the real fallback is exercised.
        """
        query = "Larry Okafor"
        assert find_actor_in_cast(query, FICTIONAL_CAST) is None

        match = _resolve_actor(query, FICTIONAL_CAST, llm=llm)

        assert match is not None
        assert match.matched_name == "Laurence Okafor"

    async def test_nickname_resolved_through_validate_move(self, llm):
        """The real LLM is reached through validate_move's own plumbing.

        The TMDb client is an in-memory stub serving the made-up cast, so no
        TMDb call is made and no TMDb data reaches the provider. This keeps
        end-to-end coverage of llm being threaded from validate_move through
        _check_candidate into _resolve_actor, which the removed TMDb-backed
        test used to provide.
        """
        tmdb = AsyncMock()
        tmdb.search_movies.return_value = [FICTIONAL_MOVIE]
        tmdb.get_movie_cast.return_value = [
            CastMember(id=i + 1, name=n) for i, n in enumerate(FICTIONAL_CAST)
        ]

        result = await validate_move(
            tmdb,
            "Marguerite Delacroix",
            "The Lantern Keepers",
            "Larry Okafor",
            from_actor_id=1,
            llm=llm,
        )

        assert result.valid is True
        assert result.to_actor_found is True
        assert result.to_actor_name == "Laurence Okafor"
