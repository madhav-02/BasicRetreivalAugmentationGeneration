import asyncio
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.evals.answers import AnswerScore, report, score_answers
from app.evals.questions import Kind, Question
from app.generation.answer import NOT_FOUND
from app.settings import get_settings
from tests.test_answer import ScriptedModel
from tests.test_judge import FakeJudge
from tests.test_retrieval_score import Lookup, source
from tests.test_search import EXPENSES, HOURS, LEAVE, library

__all__ = ["library"]  # a fixture, used by name


def run(model: ScriptedModel, judge: FakeJudge) -> list[AnswerScore]:
    questions = [
        Question(
            id="leave", kind=Kind.FACT, question="leave", answer="25", sources=(source("25 days"),)
        ),
        Question(
            id="taxis",
            kind=Kind.FACT,
            question="taxis",
            answer="$45",
            sources=(source("Taxis up"),),
        ),
        Question(id="moon", kind=Kind.UNANSWERABLE, question="moon"),
    ]

    async def score() -> list[AnswerScore]:
        engine = create_async_engine(get_settings().database_url)
        embedder = Lookup({"leave": LEAVE, "taxis": EXPENSES, "moon": HOURS})
        try:
            async with AsyncSession(engine) as session:
                return await score_answers(session, embedder, model, judge, questions)
        finally:
            await engine.dispose()

    return asyncio.run(score())


def test_every_question_is_searched_answered_and_judged(library: dict[str, UUID]) -> None:
    judge = FakeJudge(correct="fail")
    scores = run(ScriptedModel("It says so [1]."), judge)
    assert [s.answer.citations[0].passage.text for s in scores] == [
        "25 days of leave",
        "Taxis up to $45",
        "Office opens at 9",
    ]
    text = report(scores)
    assert "correct answers    0.0% (0 of 2)" in text
    assert "backed by sources  100.0% (3 of 3)" in text
    assert "correct refusals   0.0% (0 of 1)" in text
    assert "- moon: moon\n    wrong: Answered a question" in text


def test_refusing_everything_is_only_right_for_the_unanswerable(library: dict[str, UUID]) -> None:
    text = report(run(ScriptedModel(NOT_FOUND), FakeJudge()))
    assert "correct answers    0.0% (0 of 2)" in text
    assert "backed by sources  none to score" in text
    assert "correct refusals   100.0% (1 of 1)" in text
    assert "wrongly refused    100.0% (2 of 2)" in text
