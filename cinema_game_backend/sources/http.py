"""The game's lookup and puzzle maker over a source service's API (ADR 0011 §1).

The game names no source here: a service at ``DATA_SOURCE_URL`` answers the
same questions as ``sources.base`` asks, in its ``/v1`` API, and this adapter
translates. A service that is down, slow or refusing (503) makes the game's
data source unavailable; any other error is a defect, and propagates.
"""

import os
import time
from collections.abc import Awaitable, Callable, Mapping

import httpx

from ..models.ids import EntityId
from .base import Movie, Person, Puzzle, PuzzleActor, SourceUnavailable

# A lookup is one call while a player waits on a move. A puzzle may wait on a
# service started from zero, then on its walk.
LOOKUP_TIMEOUT = 10.0
PUZZLE_TIMEOUT = 30.0

# Cloud Run's metadata server issues identity tokens for the service account
# the revision runs as. A token lasts an hour; one is reused for 50 minutes.
METADATA_IDENTITY_URL = (
    "http://metadata.google.internal/computeMetadata/v1"
    "/instance/service-accounts/default/identity"
)
TOKEN_REUSE_SECONDS = 50 * 60

Token = Callable[[], Awaitable[str]]


class MetadataIdentityToken:
    """An identity token for ``audience``, from the metadata server."""

    def __init__(
        self,
        audience: str,
        *,
        client: httpx.AsyncClient,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.audience = audience
        self.client = client
        self.clock = clock
        self._token: str | None = None
        self._fetched_at = 0.0

    async def __call__(self) -> str:
        now = self.clock()
        if self._token is None or now - self._fetched_at >= TOKEN_REUSE_SECONDS:
            response = await self.client.get(
                METADATA_IDENTITY_URL,
                params={"audience": self.audience},
                headers={"Metadata-Flavor": "Google"},
            )
            response.raise_for_status()
            self._token, self._fetched_at = response.text, now
        return self._token


def _person(person: dict) -> Person:
    return Person(id=person["id"], name=person["name"], profile_url=person["image_url"])


def _actor(person: dict) -> PuzzleActor:
    return {
        "name": person["name"],
        "id": person["id"],
        "profile_url": person["image_url"],
    }


def _step(step: dict) -> dict:
    if step["type"] == "actor":
        return {"type": "actor", **_actor(step)}
    # The service gives posters only (ADR 0012), so no step has a backdrop.
    return {
        "type": "movie",
        "title": step["title"],
        "id": step["id"],
        "year": step["year"],
        "poster_url": step["poster_url"],
        "backdrop_url": None,
    }


class HttpSource:
    """A lookup and a puzzle maker over a source service at ``url``."""

    def __init__(
        self, url: str, *, client: httpx.AsyncClient, token: Token | None = None
    ) -> None:
        self.url = url.rstrip("/")
        self.client = client
        self.token = token

    async def _get(self, path: str, *, params: dict, timeout: float) -> dict:
        headers = {}
        if self.token is not None:
            headers["Authorization"] = f"Bearer {await self.token()}"
        try:
            response = await self.client.get(
                f"{self.url}{path}", params=params, headers=headers, timeout=timeout
            )
        except httpx.TransportError as error:
            raise SourceUnavailable(f"{path}: {error!r}") from error
        if response.status_code == 503:
            raise SourceUnavailable(f"{path}: 503 {response.text}")
        response.raise_for_status()
        return response.json()

    async def persons_named(self, name: str) -> list[Person]:
        found = await self._get(
            "/v1/people", params={"name": name}, timeout=LOOKUP_TIMEOUT
        )
        return [_person(p) for p in found["people"]]

    async def movies_titled(self, title: str) -> list[Movie]:
        found = await self._get(
            "/v1/movies", params={"title": title}, timeout=LOOKUP_TIMEOUT
        )
        return [Movie(**m) for m in found["movies"]]

    async def cast_members_named(
        self, movie_id: EntityId, names: list[str]
    ) -> dict[str, list[Person]]:
        found = await self._get(
            f"/v1/movies/{movie_id}/cast/match",
            params={"name": names},
            timeout=LOOKUP_TIMEOUT,
        )
        return {
            match["name"]: [_person(p) for p in match["people"]]
            for match in found["matches"]
        }

    async def make_puzzle(self, difficulty: str) -> Puzzle:
        found = await self._get(
            "/v1/puzzles", params={"difficulty": difficulty}, timeout=PUZZLE_TIMEOUT
        )
        return {
            "start_actor": _actor(found["start"]),
            "end_actor": _actor(found["end"]),
            "difficulty": found["difficulty"],
            "min_moves": found["min_moves"],
            "known_solution": [_step(s) for s in found["known_solution"]],
        }

    async def aclose(self) -> None:
        await self.client.aclose()


def create_http_source(
    url: str, *, environ: Mapping[str, str] = os.environ
) -> HttpSource:
    """The adapter for the service at ``url``.

    On Cloud Run (which sets ``K_SERVICE``), each request carries an identity
    token for the service's URL. Elsewhere, such as a service run locally, none.
    """
    client = httpx.AsyncClient()
    url = url.rstrip("/")
    token = (
        MetadataIdentityToken(url, client=client) if "K_SERVICE" in environ else None
    )
    return HttpSource(url, client=client, token=token)
