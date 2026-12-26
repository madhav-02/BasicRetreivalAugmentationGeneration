import asyncio
from collections.abc import Sequence
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.embeddings import Embeddings, InputType
from app.retrieval.hybrid import UNRANKED_LIMIT, fuse, search_question
from app.retrieval.rerank import Ranking, RerankError
from app.retrieval.search import DEFAULT_LIMIT, Hit
from app.settings import get_settings
from tests.conftest import OWNER, STRANGER
from tests.test_keywords import CODES, add
from tests.test_pipeline import FakeEmbedder
from tests.test_search import EXPENSES, HOURS, LEAVE, MODEL, library

__all__ = ["library"]  # a fixture, used by name


def hits(names: str) -> list[Hit]:
    """One passage per letter, in that order. The same letter is always the same passage."""
    return [
        Hit(UUID(int=ord(n)), UUID(int=0), "a.pdf", n, [], 1, 1, score=9 - place)
        for place, n in enumerate(names)
    ]


def fused(by_meaning: str, by_keyword: str, limit: int = 8) -> str:
    return "".join(h.text for h in fuse(hits(by_meaning), hits(by_keyword), limit))


def test_a_passage_both_searches_found_beats_one_that_only_one_did() -> None:
    assert fused("abc", "cxy")[0] == "c"


def test_meaning_counts_for_more_than_keywords() -> None:
    assert fused("a", "x") == "ax"


def test_the_best_keyword_match_makes_the_list_even_if_meaning_missed_it() -> None:
    by_meaning = "".join(chr(ord("A") + n) for n in range(40))
    assert "~" in fused(by_meaning, "~", limit=UNRANKED_LIMIT)


@pytest.mark.parametrize(
    ("by_meaning", "by_keyword", "result"),
    [("abc", "", "abc"), ("", "xyz", "xyz"), ("", "", ""), ("ab", "ab", "ab")],
)
def test_one_list_can_be_empty_and_nothing_repeats(
    by_meaning: str, by_keyword: str, result: str
) -> None:
    assert fused(by_meaning, by_keyword) == result


def test_scores_are_the_new_totals() -> None:
    [first, second] = fuse(hits("ab"), hits("a"), limit=8)
    assert first.score == pytest.approx(1 / 11 + 0.7 / 11)
    assert second.score == pytest.approx(1 / 12)


class QuestionEmbedder(FakeEmbedder):
    """Embeds every question as the given direction, under the searched model's name."""

    model = MODEL

    def __init__(self, vector: list[float]) -> None:
        super().__init__()
        self.vector = vector

    async def embed(self, texts: Sequence[str], input_type: InputType) -> Embeddings:
        self.calls.append((list(texts), input_type))
        return Embeddings([self.vector for _ in texts], 3)


def ask(
    embedder: QuestionEmbedder, question: str, limit: int = DEFAULT_LIMIT, owner: UUID = OWNER
) -> list[Hit]:
    async def run() -> list[Hit]:
        engine = create_async_engine(get_settings().database_url)
        try:
            async with AsyncSession(engine) as session:
                return await search_question(session, embedder, question, limit, owner=owner)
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
    assert DEFAULT_LIMIT == 5
    assert len(ask(QuestionEmbedder(LEAVE), "leave?", limit=1)) == 1


def test_blank_question_is_refused_without_calling_the_provider() -> None:
    embedder = QuestionEmbedder(LEAVE)
    with pytest.raises(ValueError, match="Ask a question"):
        ask(embedder, "   ")
    assert embedder.calls == []


def test_an_exact_code_comes_first_even_when_meaning_puts_it_last(
    library: dict[str, UUID],
) -> None:
    add(library["handbook.pdf"], *CODES)  # all stored with the same meaning
    best = ask(QuestionEmbedder(HOURS), "PR.DS-10")
    assert best[0].text == CODES[1]


def test_only_the_chosen_documents_are_searched(library: dict[str, UUID]) -> None:
    async def run(*names: str) -> set[str]:
        engine = create_async_engine(get_settings().database_url)
        try:
            async with AsyncSession(engine) as session:
                found = await search_question(
                    session,
                    QuestionEmbedder(LEAVE),
                    "leave days",  # both searches would find it in either document
                    documents=[library[name] for name in names],
                    owner=OWNER,
                )
                return {h.filename for h in found}
        finally:
            await engine.dispose()

    assert asyncio.run(run("policy.pdf")) == {"policy.pdf"}
    assert asyncio.run(run("policy.pdf", "handbook.pdf")) == {"policy.pdf", "handbook.pdf"}
    assert asyncio.run(run("draft.pdf")) == set()  # chosen, but not ready


@pytest.mark.usefixtures("library")
def test_only_your_own_documents_are_searched() -> None:
    assert len(ask(QuestionEmbedder(LEAVE), "leave days")) > 0
    assert ask(QuestionEmbedder(LEAVE), "leave days", owner=STRANGER) == []


class Reversing:
    """A reranker that turns the order around, or fails."""

    model = "rerank-3"

    def __init__(self, fails: bool = False) -> None:
        self.fails = fails

    async def rerank(self, question: str, hits: Sequence[Hit]) -> Ranking:
        if self.fails:
            raise RerankError("Voyage refused to rerank (HTTP 429)")
        return Ranking(list(reversed(hits)), 50)


@pytest.mark.usefixtures("library")
def test_reranking_decides_the_order_and_a_failure_keeps_the_merged_one() -> None:
    async def run(reranker: Reversing | None) -> list[str]:
        engine = create_async_engine(get_settings().database_url)
        try:
            async with AsyncSession(engine) as session:
                embedder = QuestionEmbedder(LEAVE)
                found = await search_question(session, embedder, "taxis", 2, reranker, owner=OWNER)
                return [h.text for h in found]
        finally:
            await engine.dispose()

    merged = asyncio.run(run(None))
    assert len(merged) == 2
    # Taken from further down than the 2 asked for, so more than those were reranked.
    assert asyncio.run(run(Reversing()))[0] not in merged
    unranked = asyncio.run(run(Reversing(fails=True)))
    assert unranked[:2] == merged
    assert len(unranked) > 2  # a less exact order, so more of them
