"""Scores search on its own: did the right passages reach the model, and how high up?

Two numbers, each from 0 to 1 and averaged over the questions:

- recall: the share of the passages a question needs that search returned. A question
  needing two passages, with one found, scores 0.5.
- MRR (mean reciprocal rank): 1 divided by the position of the first right passage. First
  place scores 1, second 1/2, fourth 1/4, and not found 0.

A passage is right if it comes from the source's document and contains its quote. When the
same text appears twice in a document, either copy counts.

To score the questions in data/evals: python -m app.evals.retrieval
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.budget import SpendingLimitError
from app.db.models import Chunk, Document, DocumentStatus
from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.evals.questions import (
    Kind,
    Question,
    QuestionsError,
    Source,
    load_questions,
    normalise,
)
from app.generation.llm import ChatModel, ModelError
from app.generation.rewrite import rewrite_model, standalone_question
from app.retrieval.hybrid import find_passages
from app.retrieval.rerank import Reranker, VoyageReranker
from app.retrieval.search import DEFAULT_LIMIT, Hit
from app.settings import get_settings


@dataclass(frozen=True)
class QuestionScore:
    question: Question
    ranks: tuple[int | None, ...]  # where each source was found, 1 being first
    unsearchable: tuple[Source, ...] = ()  # in no stored passage, so search can't find them

    @property
    def recall(self) -> float:
        return sum(rank is not None for rank in self.ranks) / len(self.ranks)

    @property
    def reciprocal_rank(self) -> float:
        return max((1 / rank for rank in self.ranks if rank is not None), default=0.0)


@dataclass(frozen=True)
class RetrievalScore:
    questions: tuple[QuestionScore, ...]

    @property
    def recall(self) -> float:
        return sum(q.recall for q in self.questions) / len(self.questions)

    @property
    def mrr(self) -> float:
        return sum(q.reciprocal_rank for q in self.questions) / len(self.questions)


def contains(source: Source, filename: str, text: str) -> bool:
    return filename == source.document and normalise(source.quote) in normalise(text)


def find_ranks(sources: Sequence[Source], hits: Sequence[Hit]) -> tuple[int | None, ...]:
    """The position of the first hit that holds each source, or None."""
    return tuple(
        next((n for n, hit in enumerate(hits, 1) if contains(source, hit.filename, hit.text)), None)
        for source in sources
    )


async def score_retrieval(
    session: AsyncSession,
    embedder: Embedder,
    rewriter: ChatModel,
    questions: Sequence[Question],
    limit: int = DEFAULT_LIMIT,
    reranker: Reranker | None = None,
) -> RetrievalScore:
    """Searches for every question that has an answer. The others have nothing to find."""
    answerable = [q for q in questions if q.kind is not Kind.UNANSWERABLE]
    if not answerable:
        raise QuestionsError(["there are no answerable questions to score"])

    asked = [await standalone_question(rewriter, q.question, q.history) for q in answerable]
    # Embedded together: one request instead of one per question.
    embedded = await embedder.embed(asked, "query")
    rows = await session.execute(
        select(Document.filename, Chunk.text)
        .join(Chunk, Chunk.document_id == Document.id)
        .where(
            Document.status == DocumentStatus.READY,
            Chunk.embedding_model == embedder.model,
            Document.filename.in_({s.document for q in answerable for s in q.sources}),
        )
    )
    stored = [(filename, text) for filename, text in rows]

    scores = []
    for question, text, vector in zip(answerable, asked, embedded.vectors, strict=True):
        hits = await find_passages(
            session, text, vector, embedder.model, limit, reranker, owner=None
        )
        scores.append(
            QuestionScore(
                question=question,
                ranks=find_ranks(question.sources, hits),
                unsearchable=tuple(
                    s for s in question.sources if not any(contains(s, *row) for row in stored)
                ),
            )
        )
    return RetrievalScore(tuple(scores))


def report(score: RetrievalScore, limit: int = DEFAULT_LIMIT) -> str:
    lines = [
        f"recall@{limit}  {score.recall:.1%}",
        f"MRR       {score.mrr:.3f}",
        f"questions {len(score.questions)}",
    ]
    missed = [q for q in score.questions if q.recall < 1]
    if missed:
        lines.append("\nNot fully found:")
    for item in missed:
        lines.append(f"- {item.question.id}: {item.question.question}")
        for source, rank in zip(item.question.sources, item.ranks, strict=True):
            if rank is not None:
                continue
            where = f"{source.document}, page {source.page}"
            if source in item.unsearchable:
                where += " (in no stored passage: not uploaded, not read, or split in two)"
            lines.append(f"    missing: {where}")
    return "\n".join(lines)


async def _main() -> None:
    settings = get_settings()
    questions = load_questions(settings.data_dir / "evals" / "questions.toml")
    # Held-out questions stay unseen until the final test, so tuning can't aim for them.
    questions = [q for q in questions if not q.held_out]
    engine = create_async_engine(settings.database_url)
    try:
        async with (
            VoyageEmbedder.from_settings() as embedder,
            VoyageReranker.from_settings(patient=True) as reranker,
            rewrite_model() as rewriter,
            AsyncSession(engine) as session,
        ):
            score = await score_retrieval(session, embedder, rewriter, questions, reranker=reranker)
            print(report(score))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except (EmbeddingError, SpendingLimitError, ModelError, QuestionsError) as error:
        raise SystemExit(str(error)) from None
