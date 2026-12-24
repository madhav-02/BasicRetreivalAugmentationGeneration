"""Finds passages both ways, by meaning and by exact words, and merges the two lists.

The scores of the two searches can't be compared, so the merge uses only positions, a method
called reciprocal rank fusion. Each list gives a passage 1 / (10 + its position), keywords
count a little less, and the passages with the highest totals win. So one that both searches
like beats one that only a single search puts slightly higher.
"""

import asyncio
import sys
from collections.abc import Collection, Sequence
from dataclasses import replace
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.retrieval.keywords import search_keywords
from app.retrieval.search import DEFAULT_LIMIT, Hit, search_chunks
from app.settings import get_settings

# How many passages each search puts forward for the merge.
CANDIDATES = 40

# These two were chosen together, on the test questions.
#
# Keywords count for less because most questions are sentences, where search by meaning is
# clearly better: with equal weight, keywords pushed out passages that it had found.
#
# Smoothing sets how much more the first places count than later ones. The usual 60 is nearly
# flat, so with a lower weight a passage that only keywords found could never make the final
# list, even in first place. That would lose the exact codes that keywords are here for.
SMOOTHING = 10
KEYWORD_WEIGHT = 0.7


def fuse(by_meaning: Sequence[Hit], by_keyword: Sequence[Hit], limit: int) -> list[Hit]:
    """The best `limit` passages from both lists, best first. Each `score` is the new total."""
    totals: dict[UUID, float] = {}
    hits: dict[UUID, Hit] = {}
    for found, weight in ((by_meaning, 1.0), (by_keyword, KEYWORD_WEIGHT)):
        for position, hit in enumerate(found, 1):
            hits.setdefault(hit.chunk_id, hit)
            totals[hit.chunk_id] = totals.get(hit.chunk_id, 0) + weight / (SMOOTHING + position)
    # Sorting keeps equal totals in order, so search by meaning wins a tie.
    best = sorted(totals, key=lambda chunk_id: totals[chunk_id], reverse=True)[:limit]
    return [replace(hits[chunk_id], score=totals[chunk_id]) for chunk_id in best]


async def search_both(
    session: AsyncSession,
    question: str,
    query_vector: list[float],
    model: str,
    limit: int,
    documents: Collection[UUID] | None = None,
) -> list[Hit]:
    """The `limit` passages that best match `question`, whose embedding is `query_vector`."""
    candidates = max(limit, CANDIDATES)
    by_meaning = await search_chunks(session, query_vector, model, candidates, documents)
    by_keyword = await search_keywords(session, question, model, candidates, documents)
    return fuse(by_meaning, by_keyword, limit)


async def search_question(
    session: AsyncSession,
    embedder: Embedder,
    question: str,
    limit: int = DEFAULT_LIMIT,
    documents: Collection[UUID] | None = None,
) -> list[Hit]:
    """The passages most likely to answer `question`, best first. `documents` narrows the
    search to those; None means all of them."""
    question = question.strip()
    if not question:
        raise ValueError("Ask a question to search for.")
    embedded = await embedder.embed([question], "query")
    return await search_both(
        session, question, embedded.vectors[0], embedder.model, limit, documents
    )


async def _main(question: str) -> None:
    engine = create_async_engine(get_settings().database_url)
    try:
        async with VoyageEmbedder.from_settings() as embedder, AsyncSession(engine) as session:
            hits = await search_question(session, embedder, question)
    finally:
        await engine.dispose()
    if not hits:
        print("No passages found. Upload a document and wait until it is ready.")
    for rank, hit in enumerate(hits, 1):
        print(hit.describe(rank))


if __name__ == "__main__":
    # Try it: python -m app.retrieval.hybrid "How many days off do I get?"
    try:
        asyncio.run(_main(" ".join(sys.argv[1:])))
    except (EmbeddingError, ValueError) as error:
        raise SystemExit(str(error)) from None
