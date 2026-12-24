import asyncio
from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.embeddings import Embeddings, InputType
from app.evals.questions import Kind, Question, QuestionsError, Source
from app.evals.retrieval import (
    QuestionScore,
    RetrievalScore,
    find_ranks,
    report,
    score_retrieval,
)
from app.generation.rewrite import Exchange
from app.retrieval.search import Hit
from app.settings import get_settings
from tests.test_answer import ScriptedModel
from tests.test_search import EXPENSES, HOURS, LEAVE, MODEL, library

__all__ = ["library"]  # a fixture, used by name


def source(quote: str, document: str = "handbook.pdf") -> Source:
    return Source(document=document, page=1, quote=quote)


def question(name: str, *sources: Source, kind: Kind = Kind.FACT) -> Question:
    return Question(id=name, kind=kind, question=name, answer="x", sources=sources)


def hit(text: str, filename: str = "handbook.pdf") -> Hit:
    return Hit(uuid4(), uuid4(), filename, text, [], 1, 1, 0.5)


def test_scores_match_a_hand_worked_example() -> None:
    # question  sources found at   recall      reciprocal rank
    # a         1st                1/1 = 1     1/1 = 1
    # b         4th                1/1 = 1     1/4 = 0.25
    # c         not found          0/1 = 0     0
    # d         not found and 2nd  1/2 = 0.5   1/2 = 0.5
    # average                      2.5/4       1.75/4
    s = source("any quote")
    score = RetrievalScore(
        (
            QuestionScore(question("a", s), (1,)),
            QuestionScore(question("b", s), (4,)),
            QuestionScore(question("c", s), (None,)),
            QuestionScore(question("d", s, s), (None, 2)),
        )
    )
    assert [q.recall for q in score.questions] == [1, 1, 0, 0.5]
    assert [q.reciprocal_rank for q in score.questions] == [1, 0.25, 0, 0.5]
    assert score.recall == 0.625
    assert score.mrr == 0.4375


def test_first_right_passage_sets_the_reciprocal_rank() -> None:
    s = source("any quote")
    assert QuestionScore(question("q", s, s), (5, 2)).reciprocal_rank == 0.5


def test_ranks_need_the_right_document_and_quote() -> None:
    hits = [
        hit("Hotels up to $180"),
        hit("Taxis up to $45", "other.pdf"),
        hit("Claims: taxis\nup to **$45** a day"),
        hit("Taxis up to $45"),
    ]
    assert find_ranks([source("taxis up to $45"), source("trains are free")], hits) == (3, None)
    assert find_ranks([source("taxis up to $45")], []) == (None,)


class Lookup:
    """Gives each question a known vector, and counts requests."""

    model = MODEL

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self.vectors = vectors
        self.calls = 0

    async def embed(self, texts: Sequence[str], input_type: InputType) -> Embeddings:
        assert input_type == "query"
        self.calls += 1
        return Embeddings([self.vectors[text] for text in texts], tokens=1)


def score(embedder: Lookup, questions: list[Question], limit: int) -> RetrievalScore:
    async def run() -> RetrievalScore:
        engine = create_async_engine(get_settings().database_url)
        try:
            async with AsyncSession(engine) as session:
                return await score_retrieval(
                    session, embedder, ScriptedModel("leave"), questions, limit
                )
        finally:
            await engine.dispose()

    return asyncio.run(run())


def test_scores_a_real_search(library: dict[str, UUID]) -> None:
    embedder = Lookup({"leave": LEAVE, "taxis": EXPENSES, "hours": HOURS})
    result = score(
        embedder,
        [
            # Closest first: "25 days of leave", then "Leave carries over".
            question(
                "leave",
                source("leave carries over", "policy.pdf"),
                source("taxis up to $45"),
                kind=Kind.MULTI,
            ),
            question("taxis", source("taxis up to $45")),
            # This passage exists only in a document that isn't ready.
            question("hours", source("draft leave rules", "draft.pdf")),
            Question(id="moon", kind=Kind.UNANSWERABLE, question="moon"),
        ],
        limit=2,
    )
    leave, taxis, hours = result.questions
    assert leave.ranks == (2, None)
    assert taxis.ranks == (1,)
    assert hours.ranks == (None,)
    assert [len(q.unsearchable) for q in result.questions] == [0, 0, 1]
    assert result.recall == 0.5  # (1/2 + 1 + 0) / 3
    assert result.mrr == 0.5  # (1/2 + 1 + 0) / 3
    assert embedder.calls == 1

    text = report(result, limit=2)
    assert "recall@2  50.0%" in text
    assert "- taxis" not in text
    assert "missing: handbook.pdf, page 1\n" in text
    assert "missing: draft.pdf, page 1 (in no stored passage" in text


def test_only_unanswerable_questions_cannot_be_scored() -> None:
    moon = Question(id="moon", kind=Kind.UNANSWERABLE, question="moon")
    with pytest.raises(QuestionsError, match="no answerable questions"):
        score(Lookup({}), [moon], limit=8)


def test_a_follow_up_is_searched_for_as_a_full_question(library: dict[str, UUID]) -> None:
    follow_up = Question(
        id="follow-up",
        kind=Kind.FACT,
        question="How much of it?",
        answer="25 days",
        sources=(source("25 days of leave"),),
        history=(Exchange("Do I get leave?", "Yes."),),
    )
    # The scripted model rewrites it to "leave". Looking up anything else would fail.
    assert score(Lookup({"leave": LEAVE}), [follow_up], limit=2).recall == 1
