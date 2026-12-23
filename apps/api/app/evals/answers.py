"""Scores the whole app: searches, answers and judges every test question.

    python -m app.evals.answers

It prints the scores, and writes a file of answers for you to mark yourself. Once you
have, `python -m app.evals.marking` shows how often the judge agreed with you.
"""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.evals.judge import Judgement, judge_answer, judge_model
from app.evals.marking import MARKING_FILE, write_marking_file
from app.evals.questions import Kind, Question, QuestionsError, load_questions
from app.generation.answer import Answer, answer_question
from app.generation.llm import ChatModel, ModelError, OllamaModel
from app.retrieval.search import DEFAULT_LIMIT, search_chunks
from app.settings import get_settings


@dataclass(frozen=True)
class AnswerScore:
    question: Question
    answer: Answer
    judgement: Judgement


async def score_answers(
    session: AsyncSession,
    embedder: Embedder,
    model: ChatModel,
    judge: ChatModel,
    questions: Sequence[Question],
    progress: Callable[[int], None] = lambda done: None,
) -> list[AnswerScore]:
    # Embedded together: one request instead of one per question.
    embedded = await embedder.embed([q.question for q in questions], "query")
    scores = []
    for question, vector in zip(questions, embedded.vectors, strict=True):
        passages = await search_chunks(session, vector, embedder.model, DEFAULT_LIMIT)
        answer = await answer_question(model, question.question, passages)
        scores.append(AnswerScore(question, answer, await judge_answer(judge, question, answer)))
        progress(len(scores))
    return scores


def share(marks: Sequence[bool]) -> str:
    if not marks:
        return "none to score"
    return f"{sum(marks) / len(marks):.1%} ({sum(marks)} of {len(marks)})"


def report(scores: Sequence[AnswerScore]) -> str:
    answerable = [s for s in scores if s.question.kind is not Kind.UNANSWERABLE]
    unanswerable = [s for s in scores if s.question.kind is Kind.UNANSWERABLE]
    supported = [s.judgement.supported.passed for s in scores if s.judgement.supported]
    lines = [
        f"correct answers    {share([s.judgement.correct.passed for s in answerable])}",
        f"backed by sources  {share(supported)}",
        f"correct refusals   {share([s.judgement.correct.passed for s in unanswerable])}",
        f"wrongly refused    {share([not s.answer.found for s in answerable])}",
    ]
    for score in scores:
        marks = {"wrong": score.judgement.correct, "unsupported": score.judgement.supported}
        failed = [f"{name}: {v.reason}" for name, v in marks.items() if v and not v.passed]
        if failed:
            lines.append(f"\n- {score.question.id}: {score.question.question}")
            lines += [f"    {line}" for line in failed]
    return "\n".join(lines)


async def _main() -> None:
    settings = get_settings()
    evals_dir = settings.data_dir / "evals"
    # Held-out questions stay unseen until the final test, so tuning can't aim for them.
    questions = [q for q in load_questions(evals_dir / "questions.toml") if not q.held_out]
    engine = create_async_engine(settings.database_url)
    try:
        async with (
            VoyageEmbedder.from_settings() as embedder,
            OllamaModel.from_settings() as model,
            judge_model() as judge,
            AsyncSession(engine) as session,
        ):
            scores = await score_answers(
                session,
                embedder,
                model,
                judge,
                questions,
                lambda done: print(f"\r{done}/{len(questions)}", end="", flush=True),
            )
    finally:
        await engine.dispose()
    print("\n" + report(scores))
    path = evals_dir / MARKING_FILE
    if write_marking_file(path, [(s.question, s.answer, s.judgement) for s in scores]):
        print(f"\nTo check the judge, mark the answers in {path.resolve()}")
    else:
        print(f"\nKept {path.resolve()}, because it has your marks in it")


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except (EmbeddingError, ModelError, QuestionsError) as error:
        raise SystemExit(f"\n{error}") from None
