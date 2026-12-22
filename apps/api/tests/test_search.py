import asyncio
import math
from collections.abc import Iterator, Sequence
from itertools import pairwise
from uuid import UUID

import pytest
from sqlalchemy import create_engine, insert, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db.models import EMBEDDING_DIMENSIONS, Chunk, Document, DocumentStatus
from app.embeddings import Embeddings, InputType
from app.retrieval.search import DEFAULT_LIMIT, Hit, search_chunks, search_question
from app.settings import get_settings
from tests.test_pipeline import FakeEmbedder

MODEL = "voyage-4"


def direction(*weights: float) -> list[float]:
    """A vector pointing mostly along the first few axes, padded with zeros."""
    return [*weights, *[0.0] * (EMBEDDING_DIMENSIONS - len(weights))]


LEAVE = direction(1, 0, 0)
EXPENSES = direction(0, 1, 0)
HOURS = direction(0, 0, 1)


@pytest.fixture
def library(database: None) -> Iterator[dict[str, UUID]]:
    """Two ready documents and one still processing, each with known passages."""
    engine = create_engine(get_settings().database_url)
    ids: dict[str, UUID] = {}
    with engine.begin() as connection:
        for name, status in [
            ("handbook.pdf", DocumentStatus.READY),
            ("policy.pdf", DocumentStatus.READY),
            ("draft.pdf", DocumentStatus.PROCESSING),
        ]:
            ids[name] = connection.execute(
                insert(Document)
                .values(filename=name, sha256=name, size_bytes=1, status=status)
                .returning(Document.id)
            ).scalar_one()

        def passage(
            document: str, position: int, body: str, vector: list[float], model: str = MODEL
        ) -> dict[str, object]:
            return {
                "document_id": ids[document],
                "position": position,
                "text": body,
                "headings": [f"Section {position}"],
                "page_start": position + 1,
                "page_end": position + 1,
                "embedding": vector,
                "embedding_model": model,
            }

        connection.execute(
            insert(Chunk),
            [
                passage("handbook.pdf", 0, "25 days of leave", LEAVE),
                passage("handbook.pdf", 1, "Taxis up to $45", EXPENSES),
                passage("policy.pdf", 0, "Office opens at 9", HOURS),
                passage("policy.pdf", 1, "Leave carries over", direction(0.9, 0, 0.1)),
                # Not searchable: the document is unfinished, or the numbers are another model's.
                passage("draft.pdf", 0, "Draft leave rules", LEAVE),
                passage("policy.pdf", 2, "Old leave text", LEAVE, model="older-model"),
            ],
        )
    yield ids
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE documents CASCADE"))
    engine.dispose()


def search(vector: list[float], limit: int = 10) -> list[Hit]:
    async def run() -> list[Hit]:
        engine = create_async_engine(get_settings().database_url)
        try:
            async with AsyncSession(engine) as session:
                return await search_chunks(session, vector, MODEL, limit)
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.mark.usefixtures("library")
def test_closest_passages_come_first() -> None:
    hits = search(LEAVE)
    assert [h.text for h in hits] == [
        "25 days of leave",
        "Leave carries over",
        "Taxis up to $45",
        "Office opens at 9",  # ties are kept in the order they were stored
    ]
    assert hits[0].score == pytest.approx(1)
    assert hits[1].score == pytest.approx(0.9 / math.hypot(0.9, 0.1))
    assert all(a.score >= b.score for a, b in pairwise(hits))


def test_hits_say_where_the_passage_is(library: dict[str, UUID]) -> None:
    [hit] = search(EXPENSES, limit=1)
    assert hit.text == "Taxis up to $45"
    assert hit.filename == "handbook.pdf"
    assert hit.document_id == library["handbook.pdf"]
    assert (hit.headings, hit.page_start, hit.page_end) == (["Section 1"], 2, 2)


@pytest.mark.usefixtures("library")
def test_unfinished_documents_and_other_models_are_left_out() -> None:
    texts = [h.text for h in search(LEAVE)]
    assert "Draft leave rules" not in texts
    assert "Old leave text" not in texts
    assert len(texts) == 4


@pytest.mark.usefixtures("library")
def test_limit_is_respected() -> None:
    assert len(search(HOURS, limit=2)) == 2


@pytest.mark.usefixtures("database")
def test_empty_library_finds_nothing() -> None:
    assert search(LEAVE) == []


class QuestionEmbedder(FakeEmbedder):
    """Embeds every question as the given direction, under the searched model's name."""

    model = MODEL

    def __init__(self, vector: list[float]) -> None:
        super().__init__()
        self.vector = vector

    async def embed(self, texts: Sequence[str], input_type: InputType) -> Embeddings:
        self.calls.append((list(texts), input_type))
        return Embeddings([self.vector for _ in texts], 3)


def ask(embedder: QuestionEmbedder, question: str, **options: int) -> list[Hit]:
    async def run() -> list[Hit]:
        engine = create_async_engine(get_settings().database_url)
        try:
            async with AsyncSession(engine) as session:
                return await search_question(session, embedder, question, **options)
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.mark.usefixtures("library")
def test_question_is_embedded_as_a_query_and_searched() -> None:
    embedder = QuestionEmbedder(EXPENSES)
    hits = ask(embedder, "  What can I claim for taxis?  ")
    assert embedder.calls == [(["What can I claim for taxis?"], "query")]
    assert hits[0].text == "Taxis up to $45"
    assert len(hits) == 4  # fewer passages than the default limit


@pytest.mark.usefixtures("library")
def test_question_search_respects_the_limit() -> None:
    assert DEFAULT_LIMIT == 8
    assert len(ask(QuestionEmbedder(LEAVE), "leave?", limit=1)) == 1


def test_blank_question_is_refused_without_calling_the_provider() -> None:
    embedder = QuestionEmbedder(LEAVE)
    with pytest.raises(ValueError, match="Ask a question"):
        ask(embedder, "   ")
    assert embedder.calls == []
