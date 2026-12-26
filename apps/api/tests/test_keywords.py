import asyncio
from uuid import UUID

import pytest
from sqlalchemy import create_engine, insert
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db.models import Chunk
from app.retrieval.keywords import search_keywords
from app.retrieval.search import Hit
from app.settings import get_settings
from tests.conftest import OWNER
from tests.test_search import LEAVE, MODEL, library

__all__ = ["library"]  # a fixture, used by name


def search(question: str, limit: int = 8) -> list[Hit]:
    async def run() -> list[Hit]:
        engine = create_async_engine(get_settings().database_url)
        try:
            async with AsyncSession(engine) as session:
                return await search_keywords(session, question, MODEL, limit, owner=OWNER)
        finally:
            await engine.dispose()

    return asyncio.run(run())


def texts(question: str) -> list[str]:
    return [hit.text for hit in search(question)]


def add(document_id: UUID, *passages: str) -> None:
    with create_engine(get_settings().database_url).begin() as connection:
        connection.execute(
            insert(Chunk),
            [
                {
                    "document_id": document_id,
                    "position": 10 + n,
                    "text": passage,
                    "embedding": LEAVE,
                    "embedding_model": MODEL,
                }
                for n, passage in enumerate(passages)
            ],
        )


CODES = (
    "PR.DS-11: Backups are created and tested",
    "PR.DS-10: Data in use is protected",
    "Attach Form 8829 to your return",
    "Attach form 4562 to your return",
    "Call 1-866-487-9243 about SP 800-161r1",
)


@pytest.mark.parametrize(
    ("question", "best"),
    [
        ("What does PR.DS-11 require?", CODES[0]),
        ("what is pr.ds-10", CODES[1]),
        ("Which form is 8829?", CODES[2]),
        ("Who do I reach on 1-866-487-9243?", CODES[4]),
        ("SP 800-161r1", CODES[4]),
    ],
)
def test_exact_codes_come_first(library: dict[str, UUID], question: str, best: str) -> None:
    add(library["handbook.pdf"], *CODES)
    assert texts(question)[0] == best


def test_a_code_must_match_as_a_whole(library: dict[str, UUID]) -> None:
    add(library["handbook.pdf"], *CODES)
    assert texts("PR.DS-99") == []


def test_a_rare_word_counts_for_more_than_a_common_one(library: dict[str, UUID]) -> None:
    add(
        library["handbook.pdf"],
        "The report covers sales, the report covers costs, one report a year",
        *(f"The report for team {n}" for n in range(5)),
        "GNMT results",
    )
    assert texts("GNMT report")[0] == "GNMT results"


def test_other_forms_of_a_word_match(library: dict[str, UUID]) -> None:
    assert texts("Can I claim a taxi?") == ["Taxis up to $45"]


def test_section_titles_are_searched(library: dict[str, UUID]) -> None:
    [hit] = search("section 0", limit=1)
    assert hit.headings == ["Section 0"]


def test_only_searchable_passages_are_found(library: dict[str, UUID]) -> None:
    # Not the unfinished document's "Draft leave rules", nor another model's "Old leave text".
    assert sorted(texts("leave")) == ["25 days of leave", "Leave carries over"]


def test_the_limit_is_respected_and_the_best_come_first(library: dict[str, UUID]) -> None:
    hits = search("leave days")
    assert [h.text for h in hits] == ["25 days of leave", "Leave carries over"]
    assert hits[0].score > hits[1].score
    assert [h.text for h in search("leave days", limit=1)] == ["25 days of leave"]


@pytest.mark.parametrize(
    "question", ["", "how is the", "?!", "'; DROP TABLE chunks; --", "a:* & !b"]
)
def test_odd_questions_are_harmless(library: dict[str, UUID], question: str) -> None:
    assert texts(question) == []
