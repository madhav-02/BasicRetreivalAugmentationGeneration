"""Scores the whole app: searches, answers and judges every test question.

    make scorecard        (or, from apps/api: python -m app.evals.scorecard)

It prints the scores, saves the run in data/evals/runs and compares it with the one before.
If it is interrupted, run it again and it continues, as long as nothing that affects the
scores has changed.

It also writes a file of answers for you to mark yourself, unless you have marks in it.
Once marked, `python -m app.evals.marking` shows how often the judge agreed with you.

    make final-check      (or: python -m app.evals.scorecard --held-out)

scores the questions that were set aside instead. Only do this once tuning is finished: a
question that has influenced a change can no longer show whether the change works in general.
"""

import asyncio
import sys
import time
from collections.abc import Callable, Sequence

from sqlalchemy import func, literal, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.budget import SpendingLimitError
from app.db.models import Chunk, Document, DocumentStatus
from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.evals.judge import JUDGE_VERSION, judge_answer, judge_model
from app.evals.marking import MARKING_FILE, write_marking_file
from app.evals.questions import Question, QuestionsError, load_questions
from app.evals.report import compare, report
from app.evals.retrieval import find_ranks
from app.evals.runs import (
    Result,
    Run,
    Setup,
    code_fingerprint,
    find_previous,
    find_unfinished,
    fingerprint,
    questions_fingerprint,
)
from app.generation.answer import PROMPT_VERSION, Answer, AnswerDone, stream_answer
from app.generation.llm import ChatModel, ModelError
from app.generation.models import answer_model
from app.generation.rewrite import rewrite_model, standalone_question
from app.retrieval.hybrid import find_passages
from app.retrieval.rerank import Reranker, VoyageReranker
from app.retrieval.search import DEFAULT_LIMIT, Hit
from app.settings import get_settings


async def describe_setup(
    session: AsyncSession,
    embedder: Embedder,
    model: ChatModel,
    judge: ChatModel,
    questions: Sequence[Question],
) -> Setup:
    return Setup(
        answer_model=model.model,
        judge_model=judge.model,
        embedding_model=embedder.model,
        prompt_version=PROMPT_VERSION,
        judge_version=JUDGE_VERSION,
        passages=DEFAULT_LIMIT,
        questions=questions_fingerprint(questions),
        documents=await _documents_fingerprint(session, embedder.model),
        code=code_fingerprint(),
    )


async def _documents_fingerprint(session: AsyncSession, embedding_model: str) -> str:
    """Covers every searchable passage, so indexing the same files differently changes it."""
    passages = func.string_agg(
        func.md5(Chunk.text), aggregate_order_by(literal(""), Chunk.position)
    )
    rows = await session.execute(
        select(Document.sha256, func.md5(passages))
        .join(Chunk, Chunk.document_id == Document.id)
        .where(Document.status == DocumentStatus.READY, Chunk.embedding_model == embedding_model)
        .group_by(Document.sha256)
        .order_by(Document.sha256)
    )
    return fingerprint([part for row in rows for part in row])


async def score_questions(
    session: AsyncSession,
    embedder: Embedder,
    model: ChatModel,
    rewriter: ChatModel,
    judge: ChatModel,
    questions: Sequence[Question],
    run: Run,
    progress: Callable[[int], None] = lambda done: None,
    reranker: Reranker | None = None,
) -> None:
    """Adds a result to `run` for every question that doesn't have one yet."""
    done = {r.question.id for r in run.results}
    waiting = [q for q in questions if q.id not in done]
    if not waiting:
        return
    # Embedded together: one request instead of one per question.
    asked = [await standalone_question(rewriter, q.question, q.history) for q in waiting]
    embedded = await embedder.embed(asked, "query")
    run.add_embedding_tokens(embedded.tokens)
    for question, text, vector in zip(waiting, asked, embedded.vectors, strict=True):
        start = time.monotonic()
        passages = await find_passages(
            session, text, vector, embedder.model, DEFAULT_LIMIT, reranker, owner=None
        )
        search_seconds = time.monotonic() - start
        answer, first_text_seconds, answer_seconds = await _timed_answer(model, text, passages)
        run.add_result(
            Result(
                question=question,
                ranks=find_ranks(question.sources, passages),
                answer=answer,
                # The judge doesn't see the conversation, so it needs the full question too.
                judgement=await judge_answer(
                    judge, question.model_copy(update={"question": text}), answer
                ),
                search_seconds=search_seconds,
                first_text_seconds=first_text_seconds,
                answer_seconds=answer_seconds,
            )
        )
        progress(len(run.results))


async def _timed_answer(
    model: ChatModel, question: str, passages: Sequence[Hit]
) -> tuple[Answer, float, float]:
    start = time.monotonic()
    first_text = None
    async for event in stream_answer(model, question, passages):
        elapsed = time.monotonic() - start
        if first_text is None:
            first_text = elapsed
        if isinstance(event, AnswerDone):
            return event.answer, first_text, elapsed
    raise ModelError("The model stopped without finishing its answer.")


async def _main(held_out: bool) -> None:
    settings = get_settings()
    evals_dir = settings.data_dir / "evals"
    questions = [q for q in load_questions(evals_dir / "questions.toml") if q.held_out == held_out]
    if not questions:
        problem = "no question is held out" if held_out else "every question is held out"
        raise QuestionsError([f"{problem}, so there is nothing to score"])
    engine = create_async_engine(settings.database_url)
    try:
        async with (
            VoyageEmbedder.from_settings() as embedder,
            VoyageReranker.from_settings(patient=True) as reranker,
            answer_model() as model,
            rewrite_model() as rewriter,
            judge_model() as judge,
            AsyncSession(engine) as session,
        ):
            setup = await describe_setup(session, embedder, model, judge, questions)
            run = find_unfinished(evals_dir / "runs", setup)
            if run:
                print(f"Continuing an interrupted run: {len(run.results)} already done")
            else:
                run = Run.start(evals_dir / "runs", setup, len(questions))
            await score_questions(
                session,
                embedder,
                model,
                rewriter,
                judge,
                questions,
                run,
                lambda done: print(f"\r{done}/{len(questions)}", end="", flush=True),
                reranker,
            )
    finally:
        await engine.dispose()
    print("\n" + report(run))
    if previous := find_previous(run):
        print("\n" + compare(previous, run))
    print(f"\nSaved in {run.path.resolve()}")
    path = evals_dir / MARKING_FILE
    if write_marking_file(path, [(r.question, r.answer, r.judgement) for r in run.results]):
        print(f"To check the judge, mark the answers in {path.resolve()}")


if __name__ == "__main__":
    try:
        asyncio.run(_main(held_out="--held-out" in sys.argv[1:]))
    except (EmbeddingError, SpendingLimitError, ModelError, QuestionsError) as error:
        raise SystemExit(f"\n{error}") from None
    except KeyboardInterrupt:
        raise SystemExit("\nStopped. Run it again to continue from here.") from None
