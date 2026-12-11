"""Functional tests for the validation agent's LLM name-matching fallback.

These tests call the real provider named by LLM_PROVIDER. They use no TMDb
data: every name in them is made up and written here, so nothing fetched from
TMDb is ever sent to an LLM.
"""

from cinema_game_backend.agents.validation_agent import _resolve_actor
from cinema_game_backend.matching import find_actor_in_cast

# A made-up cast. None of these people exist.
FICTIONAL_CAST = [
    "Marguerite Delacroix",
    "Laurence Okafor",
    "Theodora Vance",
    "Desmond Achterberg",
]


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
