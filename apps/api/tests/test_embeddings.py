import asyncio
import json
from collections.abc import Callable, Iterator

import httpx2
import pytest

from app.db.models import EMBEDDING_DIMENSIONS
from app.embeddings import (
    PATIENT_ATTEMPTS,
    EmbeddingError,
    Embeddings,
    InputType,
    VoyageEmbedder,
)
from app.settings import Settings, get_settings
from tests.test_budget import FakeBudget

Handler = Callable[[httpx2.Request], httpx2.Response]


def vector(seed: int) -> list[float]:
    return [seed + i / 10_000 for i in range(EMBEDDING_DIMENSIONS)]


def voyage_reply(request: httpx2.Request) -> httpx2.Response:
    """Answers like Voyage, but in reverse order, which the client must undo."""
    texts = json.loads(request.content)["input"]
    data = [
        {"object": "embedding", "index": i, "embedding": vector(len(text))}
        for i, text in reversed(list(enumerate(texts)))
    ]
    usage = {"total_tokens": sum(len(t) for t in texts)}
    return httpx2.Response(200, json={"object": "list", "data": data, "usage": usage})


class FakeVoyage:
    """Records requests and replies with scripted responses, then normal ones."""

    def __init__(self, *scripted: httpx2.Response | Exception) -> None:
        self.scripted = list(scripted)
        self.requests: list[httpx2.Request] = []
        self.waits: list[float] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.scripted:
            reply = self.scripted.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return voyage_reply(request)

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)

    def bodies(self) -> list[dict[str, object]]:
        return [json.loads(r.content) for r in self.requests]


def embed(
    fake: FakeVoyage,
    texts: list[str],
    input_type: InputType = "document",
    batch_tokens: int = 6000,
) -> Embeddings:
    async def run() -> Embeddings:
        async with VoyageEmbedder(
            "test-key",
            "voyage-4",
            batch_tokens,
            FakeBudget(),
            transport=httpx2.MockTransport(fake.handle),
            sleep=fake.sleep,
        ) as embedder:
            return await embedder.embed(texts, input_type)

    return asyncio.run(run())


def test_sends_the_documented_request() -> None:
    fake = FakeVoyage()
    embed(fake, ["How many days off?"], "query")
    [request] = fake.requests
    assert str(request.url) == "https://api.voyageai.com/v1/embeddings"
    assert request.headers["authorization"] == "Bearer test-key"
    assert fake.bodies() == [
        {
            "input": ["How many days off?"],
            "model": "voyage-4",
            "input_type": "query",
            "output_dimension": EMBEDDING_DIMENSIONS,
            "truncation": False,
        }
    ]


def test_returns_vectors_in_input_order_with_token_count() -> None:
    result = embed(FakeVoyage(), ["a", "bbb", "cc"])
    assert [v[0] for v in result.vectors] == [1, 3, 2]
    assert all(len(v) == EMBEDDING_DIMENSIONS for v in result.vectors)
    assert result.tokens == 6


def test_batches_stay_under_the_token_budget_and_keep_order() -> None:
    texts = [f"{i:03d} " + "word " * 100 for i in range(10)]  # about 126 tokens each
    fake = FakeVoyage()
    result = embed(fake, texts, batch_tokens=300)
    batches = [body["input"] for body in fake.bodies()]
    assert [len(b) for b in batches] == [2, 2, 2, 2, 2]  # type: ignore[arg-type]
    assert [t for b in batches for t in b] == texts  # type: ignore[attr-defined]
    assert len(result.vectors) == len(texts)


def test_text_over_the_budget_is_sent_alone_not_dropped() -> None:
    fake = FakeVoyage()
    embed(fake, ["short", "long " * 500, "short"], batch_tokens=100)
    assert [len(body["input"]) for body in fake.bodies()] == [1, 1, 1]  # type: ignore[arg-type]


def test_batches_never_exceed_voyage_text_limit() -> None:
    fake = FakeVoyage()
    embed(fake, ["x"] * 2500, batch_tokens=1_000_000)
    assert [len(body["input"]) for body in fake.bodies()] == [1000, 1000, 500]  # type: ignore[arg-type]


def test_empty_list_makes_no_request() -> None:
    fake = FakeVoyage()
    assert embed(fake, []) == Embeddings([], 0)
    assert fake.requests == []


def test_empty_text_is_refused() -> None:
    with pytest.raises(EmbeddingError, match="empty"):
        embed(FakeVoyage(), ["fine", "  "])


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_temporary_errors_are_retried_with_growing_waits(status: int) -> None:
    fake = FakeVoyage(httpx2.Response(status), httpx2.Response(status))
    result = embed(fake, ["hello"])
    assert len(result.vectors) == 1
    assert len(fake.requests) == 3
    assert len(fake.waits) == 2
    assert fake.waits[0] < fake.waits[1]


def test_network_errors_are_retried() -> None:
    fake = FakeVoyage(httpx2.ReadTimeout("slow"), httpx2.ConnectError("down"))
    assert len(embed(fake, ["hello"]).vectors) == 1
    assert len(fake.requests) == 3


def test_gives_up_after_the_last_attempt_without_waiting_again() -> None:
    fake = FakeVoyage(*[httpx2.Response(503)] * PATIENT_ATTEMPTS)
    with pytest.raises(EmbeddingError, match="HTTP 503"):
        embed(fake, ["hello"])
    assert len(fake.requests) == PATIENT_ATTEMPTS
    assert len(fake.waits) == PATIENT_ATTEMPTS - 1
    assert max(fake.waits) <= 60


def test_rate_limit_that_never_clears_says_so() -> None:
    fake = FakeVoyage(*[httpx2.Response(429)] * PATIENT_ATTEMPTS)
    with pytest.raises(EmbeddingError, match="limit on requests per minute"):
        embed(fake, ["hello"])


def test_bad_key_fails_at_once_without_revealing_it() -> None:
    fake = FakeVoyage(httpx2.Response(401, json={"detail": "Provided API key is invalid."}))
    with pytest.raises(EmbeddingError, match="rejected the API key") as error:
        embed(fake, ["hello"])
    assert "test-key" not in str(error.value)
    assert len(fake.requests) == 1


def test_invalid_request_shows_voyage_reason_without_retrying() -> None:
    fake = FakeVoyage(httpx2.Response(400, json={"detail": "Input exceeds context length."}))
    with pytest.raises(EmbeddingError, match=r"HTTP 400\)\. Input exceeds context length"):
        embed(fake, ["hello"])
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    "make_reply",
    [
        lambda r: httpx2.Response(200, text="not json"),
        lambda r: httpx2.Response(200, json={"data": []}),
        lambda r: httpx2.Response(
            200,
            json={"data": [{"index": 0, "embedding": [0.1, 0.2]}], "usage": {"total_tokens": 1}},
        ),
    ],
    ids=["not-json", "missing-embeddings", "wrong-size"],
)
def test_unexpected_responses_are_errors_not_bad_data(make_reply: Handler) -> None:
    fake = FakeVoyage(make_reply(httpx2.Request("POST", "https://x")))
    with pytest.raises(EmbeddingError):
        embed(fake, ["hello"])


@pytest.fixture
def isolated_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("POSTGRES_PASSWORD", "unused")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.usefixtures("isolated_settings")
def test_missing_key_names_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VOYAGE_API_KEY", raising=False)
    with pytest.raises(EmbeddingError, match="VOYAGE_API_KEY is not set"):
        VoyageEmbedder.from_settings()


@pytest.mark.usefixtures("isolated_settings")
def test_key_is_hidden_in_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "pa-secret")
    assert "pa-secret" not in repr(get_settings())
