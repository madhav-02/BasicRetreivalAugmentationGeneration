import asyncio
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session

from app.db.models import QueryTrace, User
from app.generation.answer import PROMPT_VERSION
from app.generation.llm import ModelError
from app.retrieval.rerank import RerankError
from app.routes import ask as ask_route
from app.settings import get_settings
from app.tracing import Trace
from tests.conftest import OWNER
from tests.test_answer import ScriptedModel
from tests.test_ask import BrokenMidway, KeepsOrder, Use, parse, use
from tests.test_conversations import ask, clean, run_sql
from tests.test_hybrid import QuestionEmbedder
from tests.test_search import EXPENSES, MODEL, library

__all__ = ["clean", "library", "use"]  # fixtures, used by name

pytestmark = pytest.mark.usefixtures("library", "clean")


def trace_of(message_id: str) -> QueryTrace | None:
    engine = create_engine(get_settings().database_url)
    with Session(engine) as session:
        trace = session.scalar(select(QueryTrace).where(QueryTrace.message_id == UUID(message_id)))
    engine.dispose()
    return trace


def ask_and_trace(client: TestClient, question: str, **options: Any) -> QueryTrace:
    trace = trace_of(ask(client, question, **options)["message_id"])
    assert trace is not None
    return trace


def test_an_answer_can_be_traced(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1], or more [99]."))
    trace = ask_and_trace(client, "What about taxis?")

    assert (trace.outcome, trace.error) == ("answered", None)
    assert trace.question == "What about taxis?"
    [cited] = [c for c in trace.candidates if "citation" in c]
    assert (cited["filename"], cited["page_start"]) == ("handbook.pdf", 2)
    assert (cited["passage"], cited["citation"]) == (1, 1)
    # Both searches found it, and its place and score are kept for each stage.
    for stage in ("meaning", "keywords", "merged", "reranked"):
        assert cited[stage]["place"] == 1
        assert cited[stage]["score"] > 0
    assert trace.removed_citations == [99]
    assert set(trace.timings_ms) == {
        "embed",
        "search",
        "rerank",
        "answer",
        "first_text",
        "total",
    }
    assert trace.tokens == {"embed": 3, "rerank": 50, "answer_in": 100, "answer_out": 20}
    assert trace.versions["answer_model"] == "scripted"
    assert trace.versions["prompt"] == PROMPT_VERSION
    assert trace.versions["embedding_model"] == MODEL
    assert trace.versions["search"]["passages"] == 5


def test_no_document_text_is_kept(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Yes [1]."))
    trace = ask_and_trace(client, "Anything?")
    assert trace.candidates
    assert "$45" not in str(trace.candidates)


def test_a_follow_up_records_the_question_that_was_searched_for(
    client: TestClient, use: Use
) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    first = ask(client, "Which trips are paid?")
    trace = ask_and_trace(client, "And taxis?", conversation_id=first["conversation_id"])
    assert trace.question == "What can I claim for taxis?"
    assert trace.tokens["rewrite_in"] == 100
    assert "rewrite" in trace.timings_ms


def test_a_failure_is_traced_without_unexpected_details(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), BrokenMidway(ModelError("Lost the connection")))
    trace = ask_and_trace(client, "Taxis?")
    assert (trace.outcome, trace.error) == ("failed", "Lost the connection")
    assert trace.candidates  # it got as far as searching

    use(QuestionEmbedder(EXPENSES), BrokenMidway(RuntimeError("secret internals")))
    assert ask_and_trace(client, "Taxis?").error == "RuntimeError"


def test_failed_reranking_is_noted(
    client: TestClient, use: Use, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse(*_: object) -> None:
        raise RerankError("Voyage refused to rerank (HTTP 429)")

    monkeypatch.setattr(KeepsOrder, "rerank", refuse)
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    trace = ask_and_trace(client, "Taxis?")
    assert (trace.outcome, trace.rerank_error) == (
        "answered",
        "Voyage refused to rerank (HTTP 429)",
    )
    assert "rerank" not in trace.tokens
    assert not any("reranked" in c for c in trace.candidates)


def test_a_stopped_answer_is_traced(use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Taxis are paid up to $45 [1]."))

    async def stop_after_first_words() -> str:
        engine = create_async_engine(get_settings().database_url)
        request = cast(
            Request, SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(engine=engine)))
        )
        try:
            events = ask_route.ask(ask_route.Question(question="Taxis?"), request, User(id=OWNER))
            saved = await anext(events)
            while (await anext(events)).event != "text":
                pass
            await events.aclose()  # type: ignore[attr-defined]
            return str(saved.data.message_id)
        finally:
            await engine.dispose()

    trace = trace_of(asyncio.run(stop_after_first_words()))
    assert trace is not None
    assert (trace.outcome, trace.error) == ("stopped", None)
    assert "answer" in trace.timings_ms


def test_a_trace_that_cannot_be_saved_does_not_lose_the_answer(
    client: TestClient, use: Use, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*_: object) -> None:
        raise RuntimeError("no space left")

    monkeypatch.setattr(Trace, "save", fail)
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    response = client.post("/ask", json={"question": "Taxis?"})
    assert "event: done" in response.text
    assert "event: error" not in response.text


def test_a_trace_goes_with_its_conversation(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    saved = ask(client, "Taxis?")
    assert trace_of(saved["message_id"]) is not None
    client.delete(f"/conversations/{saved['conversation_id']}")
    assert trace_of(saved["message_id"]) is None

    async def save_too_late() -> None:
        engine = create_async_engine(get_settings().database_url)
        async with AsyncSession(engine) as session:
            await Trace().save(session, uuid4())
        await engine.dispose()

    asyncio.run(save_too_late())


def test_cost_is_the_list_price() -> None:
    trace = Trace(versions={"embedding_model": "voyage-4", "rerank_model": "rerank-3"})
    assert trace.cost_usd == 0
    trace.tokens = {"embed": 1_000_000, "rerank": 2_000_000, "answer_in": 9_000_000}
    assert trace.cost_usd == Decimal("0.16")
    trace.versions["rerank_model"] = "something-new"
    assert trace.cost_usd is None


def test_a_trace_can_be_read_with_its_passages(
    client: TestClient,
    use: Use,
    library: dict[str, UUID],
) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    handbook = str(library["handbook.pdf"])
    body = {"question": "Taxis?", "document_ids": [handbook]}
    message_id = parse(client.post("/ask", json=body).text)[0][1]["message_id"]
    url = f"/conversations/messages/{message_id}/trace"

    trace = client.get(url).json()
    assert (trace["question"], trace["answer"]) == ("Taxis?", "Up to $45 [1].")
    assert (trace["searched_question"], trace["outcome"]) == ("Taxis?", "answered")
    assert trace["documents"] == ["handbook.pdf"]
    [cited] = [c for c in trace["candidates"] if c["citation"]]
    assert (cited["text"], cited["passage"]) == ("Taxis up to $45", 1)
    assert cited["meaning"]["place"] == 1

    # Deleting the document takes its text away, but not the record.
    assert client.delete(f"/documents/{handbook}").status_code == 204
    trace = client.get(url).json()
    assert trace["documents"] == []
    assert {c["text"] for c in trace["candidates"]} == {None}


def test_an_answer_without_a_trace_says_so(client: TestClient, use: Use) -> None:
    assert client.get(f"/conversations/messages/{uuid4()}/trace").status_code == 404
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    saved = ask(client, "Taxis?")
    run_sql("DELETE FROM query_traces")
    response = client.get(f"/conversations/messages/{saved['message_id']}/trace")
    assert response.status_code == 404
    assert "no record" in response.json()["detail"]
