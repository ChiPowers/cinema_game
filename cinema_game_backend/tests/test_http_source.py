"""The HTTP adapter: the game's lookup and puzzle maker over a source service's
API (ADR 0011 §1), against a fake service. No request leaves the process."""

import httpx
import pytest

from cinema_game_backend.sources.base import (
    Lookup,
    Movie,
    Person,
    PuzzleMaker,
    SourceUnavailable,
)
from cinema_game_backend.sources.http import (
    LOOKUP_TIMEOUT,
    METADATA_IDENTITY_URL,
    PUZZLE_TIMEOUT,
    HttpSource,
    MetadataIdentityToken,
    create_http_source,
)

URL = "https://source.example"

PUZZLE = {
    "start": {"id": "1", "name": "Ann Actor", "image_url": "https://img/ann.jpg"},
    "end": {"id": "3", "name": "Cy Costar", "image_url": None},
    "difficulty": "easy",
    "min_moves": 2,
    "known_solution": [
        {
            "type": "actor",
            "id": "1",
            "name": "Ann Actor",
            "image_url": "https://img/ann.jpg",
        },
        {
            "type": "movie",
            "id": "10",
            "title": "First Film",
            "year": "2001",
            "poster_url": "https://img/first.jpg",
        },
        {"type": "actor", "id": "2", "name": "Bo Bit", "image_url": None},
        {
            "type": "movie",
            "id": "20",
            "title": "Second Film",
            "year": None,
            "poster_url": None,
        },
        {"type": "actor", "id": "3", "name": "Cy Costar", "image_url": None},
    ],
}


class Service:
    """A fake source service: answers by path, and records every request."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.status: int | None = None
        self.raises: Exception | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.raises is not None:
            raise self.raises
        if self.status is not None:
            return httpx.Response(self.status, json={"detail": "no"})
        path = request.url.path
        if path == "/v1/people":
            return httpx.Response(
                200,
                json={
                    "people": [
                        {"id": "287", "name": "Brad Pitt", "image_url": "https://p"}
                    ]
                },
            )
        if path == "/v1/movies":
            return httpx.Response(
                200,
                json={
                    "movies": [
                        {
                            "id": "10195",
                            "title": "Thor",
                            "year": "2011",
                            "poster_url": "https://thor",
                        },
                        {"id": "1", "title": "Thor", "year": None, "poster_url": None},
                    ]
                },
            )
        if path == "/v1/movies/10195/cast/match":
            names = request.url.params.get_list("name")
            people = {
                "chris hemsworth": [
                    {"id": "1", "name": "Chris Hemsworth", "image_url": "https://h"}
                ],
            }
            return httpx.Response(
                200,
                json={
                    "matches": [{"name": n, "people": people.get(n, [])} for n in names]
                },
            )
        if path == "/v1/puzzles":
            return httpx.Response(200, json=PUZZLE)
        return httpx.Response(404, json={"detail": "Not Found"})


@pytest.fixture
def service():
    return Service()


def _source(service: Service, *, token=None) -> HttpSource:
    client = httpx.AsyncClient(transport=httpx.MockTransport(service))
    return HttpSource(URL, client=client, token=token)


def test_is_a_lookup_and_a_puzzle_maker(service):
    source = _source(service)
    assert isinstance(source, Lookup)
    assert isinstance(source, PuzzleMaker)


async def test_persons_named(service):
    persons = await _source(service).persons_named("brad pitt")

    [request] = service.requests
    assert str(request.url) == f"{URL}/v1/people?name=brad+pitt"
    assert persons == [Person(id="287", name="Brad Pitt", profile_url="https://p")]


async def test_movies_titled_keeps_the_sources_order(service):
    movies = await _source(service).movies_titled("Thor")

    assert service.requests[0].url.params["title"] == "Thor"
    assert movies == [
        Movie(id="10195", title="Thor", year="2011", poster_url="https://thor"),
        Movie(id="1", title="Thor"),
    ]


async def test_cast_members_named_asks_once_for_every_name(service):
    found = await _source(service).cast_members_named(
        "10195", ["chris hemsworth", "nobody"]
    )

    [request] = service.requests
    assert request.url.path == "/v1/movies/10195/cast/match"
    assert request.url.params.get_list("name") == ["chris hemsworth", "nobody"]
    assert found == {
        "chris hemsworth": [
            Person(id="1", name="Chris Hemsworth", profile_url="https://h")
        ],
        "nobody": [],
    }


async def test_make_puzzle_gives_the_puzzle_as_the_game_stores_it(service):
    puzzle = await _source(service).make_puzzle("easy")

    assert service.requests[0].url.params["difficulty"] == "easy"
    assert puzzle == {
        "start_actor": {
            "name": "Ann Actor",
            "id": "1",
            "profile_url": "https://img/ann.jpg",
        },
        "end_actor": {"name": "Cy Costar", "id": "3", "profile_url": None},
        "difficulty": "easy",
        "min_moves": 2,
        "known_solution": [
            {
                "type": "actor",
                "name": "Ann Actor",
                "id": "1",
                "profile_url": "https://img/ann.jpg",
            },
            {
                "type": "movie",
                "title": "First Film",
                "id": "10",
                "year": "2001",
                "poster_url": "https://img/first.jpg",
                "backdrop_url": None,
            },
            {"type": "actor", "name": "Bo Bit", "id": "2", "profile_url": None},
            {
                "type": "movie",
                "title": "Second Film",
                "id": "20",
                "year": None,
                "poster_url": None,
                "backdrop_url": None,
            },
            {"type": "actor", "name": "Cy Costar", "id": "3", "profile_url": None},
        ],
    }


async def test_a_trailing_slash_on_the_url_is_ignored(service):
    client = httpx.AsyncClient(transport=httpx.MockTransport(service))
    await HttpSource(f"{URL}/", client=client).persons_named("x")

    assert service.requests[0].url.path == "/v1/people"


async def test_lookups_and_puzzles_have_their_own_timeouts(service):
    source = _source(service)
    await source.persons_named("x")
    await source.make_puzzle("easy")

    lookup, puzzle = (r.extensions["timeout"]["read"] for r in service.requests)
    assert (lookup, puzzle) == (LOOKUP_TIMEOUT, PUZZLE_TIMEOUT)


async def test_a_token_is_sent_as_a_bearer_token(service):
    async def token():
        return "id-token"

    await _source(service, token=token).persons_named("x")

    assert service.requests[0].headers["Authorization"] == "Bearer id-token"


async def test_no_token_no_authorization_header(service):
    await _source(service).persons_named("x")

    assert "Authorization" not in service.requests[0].headers


@pytest.mark.parametrize(
    "failure",
    [
        {"status": 503},
        {"raises": httpx.ReadTimeout("slow")},
        {"raises": httpx.ConnectError("down")},
    ],
)
async def test_an_unavailable_source_is_reported_as_such(service, failure):
    service.status = failure.get("status")
    service.raises = failure.get("raises")

    with pytest.raises(SourceUnavailable):
        await _source(service).make_puzzle("easy")


async def test_any_other_error_is_a_defect_and_propagates(service):
    service.status = 500

    with pytest.raises(httpx.HTTPStatusError):
        await _source(service).persons_named("x")


async def test_aclose_closes_the_client(service):
    source = _source(service)
    await source.aclose()

    assert source.client.is_closed


# -- the identity token -----------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class Metadata:
    """A fake metadata server, issuing a new token on each request."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, text=f"token-{len(self.requests)}")


async def test_the_token_comes_from_the_metadata_server_for_the_audience():
    metadata = Metadata()
    client = httpx.AsyncClient(transport=httpx.MockTransport(metadata))

    token = await MetadataIdentityToken(URL, client=client)()

    [request] = metadata.requests
    assert str(request.url).startswith(METADATA_IDENTITY_URL)
    assert request.url.params["audience"] == URL
    assert request.headers["Metadata-Flavor"] == "Google"
    assert token == "token-1"


async def test_the_token_is_reused_until_shortly_before_it_expires():
    metadata = Metadata()
    clock = Clock()
    client = httpx.AsyncClient(transport=httpx.MockTransport(metadata))
    token = MetadataIdentityToken(URL, client=client, clock=clock)

    first = await token()
    clock.now += 49 * 60
    again = await token()
    clock.now += 2 * 60
    renewed = await token()

    assert (first, again, renewed) == ("token-1", "token-1", "token-2")


# -- building the adapter ----------------------------------------------------------


def test_on_cloud_run_the_adapter_uses_an_identity_token():
    source = create_http_source(URL, environ={"K_SERVICE": "cinema-backend"})

    assert isinstance(source.token, MetadataIdentityToken)
    assert source.token.audience == URL


def test_elsewhere_the_adapter_sends_no_token():
    source = create_http_source("http://localhost:8080", environ={})

    assert source.token is None
