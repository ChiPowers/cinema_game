"""Shared pytest fixtures for functional tests.

These tests exercise the provider named by LLM_PROVIDER with real
credentials from secrets/.env. They make no calls to the game's data source
and use none of its data.

Functional tests are never run in CI — they require actual API credentials
and external service access.
"""

import asyncio

import pytest

from cinema_game_backend.config import create_llm_provider
from cinema_game_backend.env import load_cinema_game_env

# Load credentials from secrets/.env
load_cinema_game_env()


@pytest.fixture(autouse=True)
async def throttle_between_tests():
    """Sleep between tests to stay under the LLM provider's rate limit.

    Conservative and calibrated for Anthropic's 30k tokens/min limit; may be
    more throttling than other providers need.
    """
    yield
    await asyncio.sleep(3)


@pytest.fixture
def llm():
    """Provide the real LLM provider selected by LLM_PROVIDER.

    Raises rather than skipping. These tests exist to exercise a real
    provider; silently skipping them is how the suite came to pass against
    a dead key for months.
    """
    return create_llm_provider()
