"""Scores the whole app: searches, answers and judges every test question.

    make scorecard        (or, from apps/api: python -m app.evals.scorecard)

It prints the scores and saves the run in data/evals/runs. If it is interrupted, run it
again and it continues, as long as nothing that affects the scores has changed.

It also writes a file of answers for you to mark yourself, unless you have marks in it.
Once marked, `python -m app.evals.marking` shows how often the judge agreed with you.
"""

import asyncio
import time
from collections.abc import Callable, Sequence
from statistics import median

from sqlalchemy import func, literal, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db.models import Chunk, Document, DocumentStatus
from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.evals.judge import JUDGE_VERSION, judge_answer, judge_model
from app.evals.marking import MARKING_FILE, write_marking_file
from app.evals.questions import Kind, Question, QuestionsError, load_questions
from app.evals.retrieval import QuestionScore, RetrievalScore, find_ranks
from app.evals.runs import (
    Result,
    Run,
    Setup,
    code_fingerprint,
    find_unfinished,
    fingerprint,
    questions_fingerprint,
)
from app.generation.answer import PROMPT_VERSION, Answer, AnswerDone, stream_answer
from app.generation.llm import ChatModel, ModelError, OllamaModel
from app.retrieval.search import DEFAULT_LIMIT, Hit, search_chunks
from app.settings import get_settings

# Dollars per million tokens, from docs.voyageai.com/docs/pricing in December 2026. The
# first 200 million are free. Local models cost nothing.
EMBEDDING_PRICES = {"voyage-4-large": 0.12, "voyage-4": 0.06, "voyage-4-lite": 0.02}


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
    judge: ChatModel,
    questions: Sequence[Question],
    run: Run,
    progress: Callable[[int], None] = lambda done: None,
) -> None:
    """Adds a result to `run` for every question that doesn't have one yet."""
    done = {r.question.id for r in run.results}
    waiting = [q for q in questions if q.id not in done]
    if not waiting:
        return
    # Embedded together: one request instead of one per question.
    embedded = await embedder.embed([q.question for q in waiting], "query")
    run.add_embedding_tokens(embedded.tokens)
    for question, vector in zip(waiting, embedded.vectors, strict=True):
        start = time.monotonic()
        passages = await search_chunks(session, vector, embedder.model, DEFAULT_LIMIT)
        search_seconds = time.monotonic() - start
        answer, first_text_seconds, answer_seconds = await _timed_answer(
            model, question.question, passages
        )
        run.add_result(
            Result(
                question=question,
                ranks=find_ranks(question.sources, passages),
                answer=answer,
                judgement=await judge_answer(judge, question, answer),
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


def share(marks: Sequence[bool]) -> str:
    if not marks:
        return "none to score"
    return f"{sum(marks) / len(marks):.1%} ({sum(marks)} of {len(marks)})"


def cost(run: Run) -> str:
    tokens = f"{run.embedding_tokens:,} embedding tokens"
    price = EMBEDDING_PRICES.get(run.setup.embedding_model)
    if price is None:
        return f"{tokens}, price unknown"
    return f"${run.embedding_tokens * price / 1_000_000:.5f} ({tokens})"


def report(run: Run) -> str:
    results = run.results
    answerable = [r for r in results if r.question.kind is not Kind.UNANSWERABLE]
    unanswerable = [r for r in results if r.question.kind is Kind.UNANSWERABLE]
    supported = [r.judgement.supported.passed for r in results if r.judgement.supported]
    lines = []
    if answerable:
        search = RetrievalScore(tuple(QuestionScore(r.question, r.ranks) for r in answerable))
        lines += [
            f"recall@{run.setup.passages:<11} {search.recall:.1%}",
            f"MRR                {search.mrr:.3f}",
        ]
    lines += [
        f"correct answers    {share([r.judgement.correct.passed for r in answerable])}",
        f"backed by sources  {share(supported)}",
        f"correct refusals   {share([r.judgement.correct.passed for r in unanswerable])}",
        f"wrongly refused    {share([not r.answer.found for r in answerable])}",
    ]
    if results:
        # The middle value: the first answer also waits for the model to load.
        lines += [
            f"search             {median(r.search_seconds for r in results) * 1000:.0f} ms",
            f"first words after  {median(r.first_text_seconds for r in results):.1f} s",
            f"whole answer after {median(r.answer_seconds for r in results):.1f} s",
        ]
    lines.append(f"cost               {cost(run)}")

    for result in results:
        judgement = result.judgement
        failed = [
            f"{name}: {verdict.reason}"
            for name, verdict in (
                ("wrong", judgement.correct),
                ("unsupported", judgement.supported),
            )
            if verdict and not verdict.passed
        ]
        if None in result.ranks:
            missing = sum(rank is None for rank in result.ranks)
            failed.append(f"not found by search: {missing} of {len(result.ranks)} passages")
        if failed:
            lines.append(f"\n- {result.question.id}: {result.question.question}")
            lines += [f"    {line}" for line in failed]
    return "\n".join(lines)


async def _main() -> None:
    settings = get_settings()
    evals_dir = settings.data_dir / "evals"
    # Held-out questions stay unseen until the final test, so tuning can't aim for them.
    questions = [q for q in load_questions(evals_dir / "questions.toml") if not q.held_out]
    if not questions:
        raise QuestionsError(["every question is held out, so there is nothing to score"])
    engine = create_async_engine(settings.database_url)
    try:
        async with (
            VoyageEmbedder.from_settings() as embedder,
            OllamaModel.from_settings() as model,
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
                judge,
                questions,
                run,
                lambda done: print(f"\r{done}/{len(questions)}", end="", flush=True),
            )
    finally:
        await engine.dispose()
    print("\n" + report(run))
    print(f"\nSaved in {run.path.resolve()}")
    path = evals_dir / MARKING_FILE
    if write_marking_file(path, [(r.question, r.answer, r.judgement) for r in run.results]):
        print(f"To check the judge, mark the answers in {path.resolve()}")


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except (EmbeddingError, ModelError, QuestionsError) as error:
        raise SystemExit(f"\n{error}") from None
    except KeyboardInterrupt:
        raise SystemExit("\nStopped. Run it again to continue from here.") from None
