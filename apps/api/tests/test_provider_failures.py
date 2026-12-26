"""Asks real questions while Voyage or Ollama is made to fail in every way they can."""

import asyncio
from collections.abc import Callable
from types import SimpleNamespace
from typing import cast
from uuid import UUID

import httpx2
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import create_async_engine

from app.db.models import User
from app.embeddings import BUSY_NOTICE, MAX_ATTEMPTS, OUTAGE_NOTICE, VoyageEmbedder
from app.generation.llm import OllamaModel
from app.retrieval.rerank import VoyageReranker
from app.routes import ask as ask_route
from app.settings import get_settings
from tests.conftest import OWNER
from tests.test_answer import ScriptedModel
from tests.test_ask import Event, Use, parse, use
from tests.test_budget import FakeBudget
from tests.test_conversations import clean
from tests.test_embeddings import FakeVoyage
from tests.test_hybrid import QuestionEmbedder
from tests.test_search import EXPENSES, library
from tests.test_tracing import trace_of

__all__ = ["clean", "library", "use"]  # fixtures, used by name

pytestmark = pytest.mark.usefixtures("library", "clean")

Failure = httpx2.Response | Exception
Fail = Callable[..., FakeVoyage]


@pytest.fixture
def voyage(use: Use, monkeypatch: pytest.MonkeyPatch) -> Fail:
    """The real embedder, talking to a Voyage that gives these replies and then works."""

    def setup(*replies: Failure) -> FakeVoyage:
        use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
        fake = FakeVoyage(*replies)

        def make(user_id: UUID, on_wait: Callable[[str], None]) -> VoyageEmbedder:
            return VoyageEmbedder(
                "secret-key",
                "voyage-4",
                6000,
                FakeBudget(),
                patient=False,
                on_wait=on_wait,
                transport=httpx2.MockTransport(fake.handle),
                sleep=fake.sleep,
            )

        monkeypatch.setattr(ask_route, "make_embedder", make)
        return fake

    return setup


def ask(client: TestClient) -> list[Event]:
    return parse(client.post("/ask", json={"question": "Taxis?"}).text)


def statuses(events: list[Event]) -> list[str]:
    return [data["message"] for name, data in events if name == "status"]


def test_a_rate_limit_is_waited_for_and_you_are_told(client: TestClient, voyage: Fail) -> None:
    fake = voyage(*[httpx2.Response(429)] * 5)
    events = ask(client)
    assert BUSY_NOTICE in statuses(events)
    assert events[-1][0] == "done"
    assert sum(fake.waits) > 40  # a minute's limit needs about that long to pass


def test_a_rate_limit_that_never_passes_says_what_to_do(client: TestClient, voyage: Fail) -> None:
    voyage(*[httpx2.Response(429)] * MAX_ATTEMPTS)
    name, data = ask(client)[-1]
    assert (name, "Wait a minute" in data["message"]) == ("error", True)


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (httpx2.Response(503), "Voyage is having problems"),
        (httpx2.ReadTimeout("secret-key"), "Voyage took too long"),
        (httpx2.ConnectError("secret-key"), "Can't reach Voyage"),
    ],
)
def test_an_outage_is_reported_soon(
    client: TestClient, voyage: Fail, failure: Failure, message: str
) -> None:
    fake = voyage(*[failure] * MAX_ATTEMPTS)
    events = ask(client)
    assert OUTAGE_NOTICE in statuses(events)
    assert events[-1][0] == "error"
    assert message in events[-1][1]["message"]
    assert "secret-key" not in str(events)
    assert sum(fake.waits) < 10


def test_a_short_outage_is_not_noticed_in_the_answer(client: TestClient, voyage: Fail) -> None:
    voyage(httpx2.Response(502), httpx2.ReadTimeout("slow"))
    assert ask(client)[-1][0] == "done"


@pytest.mark.parametrize(
    "failure", [httpx2.Response(429), httpx2.Response(503), httpx2.ReadTimeout("slow")]
)
def test_an_answer_survives_reranking_failing(
    client: TestClient, use: Use, monkeypatch: pytest.MonkeyPatch, failure: Failure
) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    transport = httpx2.MockTransport(FakeVoyage(failure).handle)
    monkeypatch.setattr(
        ask_route,
        "make_reranker",
        lambda user_id: VoyageReranker("key", "rerank-3", FakeBudget(), transport=transport),
    )
    assert ask(client)[-1][0] == "done"


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (httpx2.ConnectError("refused"), "Is the Ollama app running"),
        (httpx2.ReadTimeout("slow"), "took too long"),
        (httpx2.RemoteProtocolError("gone"), "Lost the connection to Ollama"),
        (httpx2.Response(500, json={"error": "out of memory"}), "out of memory"),
    ],
)
def test_ollama_failing_says_what_is_wrong(
    client: TestClient,
    use: Use,
    monkeypatch: pytest.MonkeyPatch,
    failure: Failure,
    message: str,
) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("unused"))
    transport = httpx2.MockTransport(FakeVoyage(failure).handle)
    monkeypatch.setattr(
        ask_route, "make_model", lambda: OllamaModel("http://ollama", "m", transport=transport)
    )
    name, data = ask(client)[-1]
    assert (name, message in data["message"]) == ("error", True)


def test_a_question_can_be_stopped_while_it_waits(voyage: Fail) -> None:
    fake = voyage(*[httpx2.Response(429)] * MAX_ATTEMPTS)

    async def forever(seconds: float) -> None:
        await asyncio.sleep(3600)

    fake.sleep = forever  # type: ignore[method-assign]

    async def stop_at_first_notice() -> str:
        engine = create_async_engine(get_settings().database_url)
        state = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(engine=engine)))
        try:
            async with asyncio.timeout(10):
                events = ask_route.ask(
                    ask_route.Question(question="Taxis?"), cast(Request, state), User(id=OWNER)
                )
                saved = await anext(events)
                assert (await anext(events)).event == "status"
                await events.aclose()  # type: ignore[attr-defined]
                return str(saved.data.message_id)
        finally:
            await engine.dispose()

    trace = trace_of(asyncio.run(stop_at_first_notice()))
    assert trace is not None
    assert trace.outcome == "stopped"
    assert "embed" in trace.timings_ms
