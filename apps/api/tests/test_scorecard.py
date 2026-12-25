import asyncio
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db.models import Chunk
from app.evals.questions import Kind, Question
from app.evals.report import report
from app.evals.runs import Run, Setup, find_unfinished
from app.evals.scorecard import describe_setup, score_questions
from app.generation.answer import NOT_FOUND
from app.generation.llm import Message, ModelError, StreamEvent
from app.settings import get_settings
from tests.test_answer import ScriptedModel
from tests.test_judge import FakeJudge
from tests.test_retrieval_score import Lookup, source
from tests.test_search import EXPENSES, HOURS, LEAVE, library

__all__ = ["library"]  # a fixture, used by name

QUESTIONS = [
    Question(
        id="leave", kind=Kind.FACT, question="leave", answer="25", sources=(source("25 days"),)
    ),
    Question(
        id="taxis", kind=Kind.FACT, question="taxis", answer="$45", sources=(source("Taxis up"),)
    ),
    Question(id="moon", kind=Kind.UNANSWERABLE, question="moon"),
]

REWRITER = ScriptedModel("taxis")


class FailsAfter(ScriptedModel):
    """Answers a number of questions, then breaks, like a closed laptop or stopped Ollama."""

    def __init__(self, text: str, answers: int) -> None:
        super().__init__(text)
        self.left = answers

    async def stream(self, messages: Sequence[Message]) -> AsyncIterator[StreamEvent]:
        if self.left == 0:
            raise ModelError("Lost the connection to Ollama")
        self.left -= 1
        async for event in super().stream(messages):
            yield event


def embeddings() -> Lookup:
    return Lookup({"leave": LEAVE, "taxis": EXPENSES, "moon": HOURS})


def score(folder: Path, model: ScriptedModel, judge: FakeJudge, embedder: Lookup) -> Run:
    """Continues an interrupted run if there is one, like the real command."""

    async def go() -> Run:
        engine = create_async_engine(get_settings().database_url)
        try:
            async with AsyncSession(engine) as session:
                setup = await describe_setup(session, embedder, model, judge, QUESTIONS)
                run = find_unfinished(folder, setup) or Run.start(folder, setup, len(QUESTIONS))
                await score_questions(session, embedder, model, REWRITER, judge, QUESTIONS, run)
                return run
        finally:
            await engine.dispose()

    return asyncio.run(go())


def test_every_question_is_searched_answered_and_judged(
    library: dict[str, UUID], tmp_path: Path
) -> None:
    run = score(tmp_path, ScriptedModel("It says so [1]."), FakeJudge(correct="fail"), embeddings())
    assert [r.answer.citations[0].passage.text for r in run.results] == [
        "25 days of leave",
        "Taxis up to $45",
        "Office opens at 9",
    ]
    text = report(run)
    assert "recall@5           100.0%" in text
    assert "MRR                1.000" in text
    assert "correct answers    0.0% (0 of 2)" in text
    assert "backed by sources  100.0% (3 of 3)" in text
    assert "correct refusals   0.0% (0 of 1)" in text
    assert "- moon: moon\n    wrong: Answered a question" in text


def test_refusing_everything_is_only_right_for_the_unanswerable(
    library: dict[str, UUID], tmp_path: Path
) -> None:
    text = report(score(tmp_path, ScriptedModel(NOT_FOUND), FakeJudge(), embeddings()))
    assert "correct answers    0.0% (0 of 2)" in text
    assert "backed by sources  none to score" in text
    assert "correct refusals   100.0% (1 of 1)" in text
    assert "wrongly refused    100.0% (2 of 2)" in text


def test_a_saved_run_reads_back_the_same(library: dict[str, UUID], tmp_path: Path) -> None:
    run = score(tmp_path, ScriptedModel("It says so [1]."), FakeJudge(), embeddings())
    assert run.finished
    assert Run.load(run.path) == run


def test_an_interrupted_run_continues_where_it_stopped(
    library: dict[str, UUID], tmp_path: Path
) -> None:
    with pytest.raises(ModelError):
        score(tmp_path, FailsAfter("It says so [1].", answers=2), FakeJudge(), embeddings())
    [path] = tmp_path.iterdir()
    assert len(Run.load(path).results) == 2
    with path.open("ab") as file:
        file.write(b'{"embedding_tokens":0,"resu')  # cut off while being written

    model = ScriptedModel("It says so [1].")
    run = score(tmp_path, model, FakeJudge(), embeddings())
    assert run.path == path
    assert [r.question.id for r in run.results] == ["leave", "taxis", "moon"]
    assert len(model.received) == 1  # only the question that was left
    assert run.embedding_tokens == 2  # both requests count
    assert Run.load(path) == run

    # A finished run is left alone: scoring again starts a new one.
    assert find_unfinished(tmp_path, run.setup) is None


def test_reindexing_a_document_changes_the_setup(library: dict[str, UUID], tmp_path: Path) -> None:
    async def setup(change: bool) -> Setup:
        engine = create_async_engine(get_settings().database_url)
        try:
            async with AsyncSession(engine) as session:
                if change:
                    await session.execute(
                        update(Chunk)
                        .where(Chunk.text == "Taxis up to $45")
                        .values(text="Taxis up to $50")
                    )
                # Not committed: only this session sees the change.
                return await describe_setup(
                    session, embeddings(), ScriptedModel(""), FakeJudge(), QUESTIONS
                )
        finally:
            await engine.dispose()

    before, same, after = (asyncio.run(setup(change)) for change in (False, False, True))
    assert before == same
    assert before.documents != after.documents
