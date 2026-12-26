import json
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.embeddings import EmbeddingError
from app.generation.answer import NOT_FOUND
from app.generation.llm import Message, ModelError, StreamEvent, TextDelta
from app.retrieval.rerank import Ranking
from app.retrieval.search import Hit
from app.routes import ask
from tests.test_answer import ScriptedModel
from tests.test_hybrid import QuestionEmbedder
from tests.test_search import EXPENSES, library  # noqa: F401

Event = tuple[str, dict[str, Any]]
REWRITER = ScriptedModel("What can I claim for taxis?")
Use = Callable[[QuestionEmbedder | Exception, ScriptedModel], ScriptedModel]


def parse(body: str) -> list[Event]:
    events: list[Event] = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((fields["event"], json.loads(fields["data"])))
    return events


class KeepsOrder:
    model = "rerank-3"

    async def rerank(self, question: str, hits: Sequence[Hit]) -> Ranking:
        return Ranking(list(hits), 50)


class BrokenMidway(ScriptedModel):
    def __init__(self, error: Exception) -> None:
        super().__init__("unused")
        self.error = error

    async def stream(self, messages: Sequence[Message]) -> AsyncIterator[StreamEvent]:
        yield TextDelta("Taxis cost ")
        raise self.error


@pytest.fixture
def use(monkeypatch: pytest.MonkeyPatch) -> Use:
    """Sets the embedder and model the endpoint will use."""

    def setup(embedder: QuestionEmbedder | Exception, model: ScriptedModel) -> ScriptedModel:
        @asynccontextmanager
        async def make_embedder(
            user_id: UUID, on_wait: Callable[[str], None]
        ) -> AsyncIterator[QuestionEmbedder]:
            if isinstance(embedder, Exception):
                raise embedder
            yield embedder

        @asynccontextmanager
        async def make_model() -> AsyncIterator[ScriptedModel]:
            yield model

        monkeypatch.setattr(ask, "make_embedder", make_embedder)

        @asynccontextmanager
        async def make_rewriter() -> AsyncIterator[ScriptedModel]:
            yield REWRITER

        @asynccontextmanager
        async def make_reranker(user_id: UUID) -> AsyncIterator[KeepsOrder]:
            yield KeepsOrder()

        monkeypatch.setattr(ask, "make_reranker", make_reranker)
        monkeypatch.setattr(ask, "make_model", make_model)
        monkeypatch.setattr(ask, "make_rewriter", make_rewriter)
        REWRITER.received.clear()
        return model

    return setup


def post(client: TestClient, question: str) -> tuple[int, str, list[Event]]:
    response = client.post("/ask", json={"question": question})
    events = parse(response.text) if response.status_code == 200 else []
    # Every question is saved before anything else, which test_conversations.py checks.
    if events and events[0][0] == "saved":
        events = events[1:]
    # Nor is what is shown while waiting, which has its own tests.
    events = [e for e in events if e[0] != "status"]
    return response.status_code, response.headers.get("content-type", ""), events


@pytest.mark.usefixtures("library")
def test_answer_streams_as_text_events_then_done(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Taxis are paid up to $45 [1]."))
    status, content_type, events = post(client, "What can I claim for taxis?")
    assert status == 200
    assert content_type.startswith("text/event-stream")
    *texts, (last_name, done) = events
    assert {name for name, _ in texts} == {"text"}
    assert len(texts) > 1
    assert "".join(t["text"] for _, t in texts).split() == [
        "Taxis",
        "are",
        "paid",
        "up",
        "to",
        "$45",
        "[1].",
    ]
    assert last_name == "done"
    assert done["text"] == "Taxis are paid up to $45 [1]."
    assert done["found"] is True
    assert done["input_tokens"] == 100
    [citation] = done["citations"]
    assert citation["number"] == 1
    assert citation["filename"] == "handbook.pdf"
    assert citation["page_start"] == 2


@pytest.mark.usefixtures("database")
def test_empty_library_streams_the_refusal(client: TestClient, use: Use) -> None:
    model = use(QuestionEmbedder(EXPENSES), ScriptedModel("unused"))
    _, _, events = post(client, "Anything?")
    assert [name for name, _ in events] == ["text", "done"]
    assert events[1][1]["text"] == NOT_FOUND
    assert events[1][1]["found"] is False
    assert model.received == []


@pytest.mark.usefixtures("library")
def test_model_failing_midway_ends_with_an_error_event(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), BrokenMidway(ModelError("Lost the connection to Ollama.")))
    _, _, events = post(client, "Taxis?")
    assert events == [
        ("text", {"text": "Taxis cost "}),
        ("error", {"message": "Lost the connection to Ollama."}),
    ]


@pytest.mark.usefixtures("database")
def test_search_failing_ends_with_an_error_event(client: TestClient, use: Use) -> None:
    use(EmbeddingError("VOYAGE_API_KEY is not set. Add it to .env."), ScriptedModel("unused"))
    _, _, events = post(client, "Taxis?")
    assert events == [("error", {"message": "VOYAGE_API_KEY is not set. Add it to .env."})]


@pytest.mark.usefixtures("library")
def test_unexpected_failure_hides_the_details(client: TestClient, use: Use) -> None:
    use(QuestionEmbedder(EXPENSES), BrokenMidway(RuntimeError("secret internals")))
    _, _, events = post(client, "Taxis?")
    assert events[-1] == ("error", {"message": "Something went wrong. Try again."})


@pytest.mark.parametrize("question", ["", "   ", "x" * (ask.MAX_QUESTION_LENGTH + 1)])
def test_unusable_questions_are_refused_before_streaming(client: TestClient, question: str) -> None:
    assert client.post("/ask", json={"question": question}).status_code == 422


def test_a_question_can_be_kept_to_chosen_documents(
    client: TestClient,
    use: Use,
    library: dict[str, UUID],  # noqa: F811
) -> None:
    model = use(QuestionEmbedder(EXPENSES), ScriptedModel("Not there."))
    body = {"question": "Taxis?", "document_ids": [str(library["policy.pdf"])]}
    assert client.post("/ask", json=body).status_code == 200
    prompt = model.received[0][1].content
    assert "Source: policy.pdf" in prompt
    assert "handbook.pdf" not in prompt
    assert client.post("/ask", json={"question": "Hi", "document_ids": []}).status_code == 422
