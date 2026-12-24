import asyncio
import json
from collections.abc import Callable

import httpx2
import pytest

from app.retrieval.rerank import RerankError, VoyageReranker
from app.retrieval.search import Hit
from tests.test_budget import FakeBudget
from tests.test_hybrid import hits

Handler = Callable[[httpx2.Request], httpx2.Response]


def reply(*scores: float) -> httpx2.Response:
    """Like Voyage's: best first, each pointing back to its place in the request."""
    data = [{"index": n, "relevance_score": s} for n, s in enumerate(scores)]
    data.sort(key=lambda item: item["relevance_score"], reverse=True)
    return httpx2.Response(200, json={"data": data, "usage": {"total_tokens": 9}})


def rerank(handler: Handler, passages: list[Hit]) -> list[Hit]:
    async def run() -> list[Hit]:
        transport = httpx2.MockTransport(handler)
        async with VoyageReranker(
            "secret-key", "rerank-3", FakeBudget(), transport=transport
        ) as reranker:
            return (await reranker.rerank("How much?", passages)).hits

    return asyncio.run(run())


def test_passages_come_back_in_the_new_order_with_new_scores() -> None:
    ranked = rerank(lambda request: reply(0.2, 0.9, 0.5), hits("abc"))
    assert [(h.text, h.score) for h in ranked] == [("b", 0.9), ("c", 0.5), ("a", 0.2)]


def test_the_question_and_section_titles_are_sent() -> None:
    sent: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return reply(0.5, 0.4)

    [a, b] = hits("ab")
    b.headings.extend(["Pay", "Bonus"])
    rerank(handler, [a, b])
    assert sent[0].headers["Authorization"] == "Bearer secret-key"
    assert json.loads(sent[0].content) == {
        "query": "How much?",
        "documents": ["a", "Pay > Bonus\nb"],
        "model": "rerank-3",
    }


def test_nothing_to_rank_makes_no_request() -> None:
    assert rerank(lambda request: pytest.fail("called Voyage"), []) == []


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx2.Response(429, json={"detail": "too fast"}), "HTTP 429"),
        (httpx2.Response(200, text="not json"), "unexpected response"),
        (httpx2.Response(200, json={"data": [{"index": 0}]}), "unexpected response"),
        (reply(0.5), "1 passages instead of 2"),
    ],
)
def test_bad_replies_are_errors(response: httpx2.Response, message: str) -> None:
    with pytest.raises(RerankError, match=message):
        rerank(lambda request: response, hits("ab"))


def test_no_connection_is_an_error_without_the_key() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow secret-key")

    with pytest.raises(RerankError) as caught:
        rerank(handler, hits("ab"))
    assert "took too long" in str(caught.value)
    assert "secret-key" not in str(caught.value)


def test_only_a_patient_reranker_waits_for_its_turn() -> None:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    async def run(patient: bool) -> list[Hit]:
        replies = [httpx2.Response(429), httpx2.Response(429), reply(0.1, 0.9)]
        transport = httpx2.MockTransport(lambda request: replies.pop(0))
        async with VoyageReranker(
            "key", "rerank-3", FakeBudget(), patient=patient, transport=transport, sleep=sleep
        ) as reranker:
            return (await reranker.rerank("How much?", hits("ab"))).hits

    with pytest.raises(RerankError, match="429"):
        asyncio.run(run(patient=False))
    assert waits == []
    assert [h.text for h in asyncio.run(run(patient=True))] == ["b", "a"]
    assert len(waits) == 2
