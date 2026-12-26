import asyncio
import math
from collections.abc import Iterator
from itertools import pairwise
from uuid import UUID

import pytest
from sqlalchemy import create_engine, insert, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db.models import EMBEDDING_DIMENSIONS, Chunk, Document, DocumentStatus
from app.retrieval.search import Hit, search_chunks
from app.settings import get_settings
from tests.conftest import OWNER

MODEL = "voyage-4"


def direction(*weights: float) -> list[float]:
    """A vector pointing mostly along the first few axes, padded with zeros."""
    return [*weights, *[0.0] * (EMBEDDING_DIMENSIONS - len(weights))]


LEAVE = direction(1, 0, 0)
EXPENSES = direction(0, 1, 0)
HOURS = direction(0, 0, 1)


@pytest.fixture
def library(login: dict[str, str]) -> Iterator[dict[str, UUID]]:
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
                .values(user_id=OWNER, filename=name, sha256=name, size_bytes=1, status=status)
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
                return await search_chunks(session, vector, MODEL, limit, owner=OWNER)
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
