"""Finds passages both ways, by meaning and by exact words, and merges the two lists.

The scores of the two searches can't be compared, so the merge uses only positions, a method
called reciprocal rank fusion. Each list gives a passage 1 / (10 + its position), keywords
count a little less, and the passages with the highest totals win. So one that both searches
like beats one that only a single search puts slightly higher.
"""

import asyncio
import logging
import sys
from collections.abc import Collection, Sequence
from dataclasses import replace
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.budget import SpendingLimitError
from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.retrieval.keywords import search_keywords
from app.retrieval.rerank import Reranker, RerankError, VoyageReranker
from app.retrieval.search import DEFAULT_LIMIT, Hit, search_chunks
from app.settings import get_settings
from app.tracing import Trace

logger = logging.getLogger(__name__)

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

# How many of the merged passages are reranked. 40 did no better on the test questions, and
# is more than Voyage accepts at once from an account without a payment method.
RERANK_CANDIDATES = 20
# How many are used if reranking fails. The merged order is less exact, so a few more are
# needed: the best match for a rare code can be as low as sixth in it.
UNRANKED_LIMIT = 8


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
    trace: Trace | None = None,
    *,
    owner: UUID | None,
) -> list[Hit]:
    """The `limit` passages that best match `question`, whose embedding is `query_vector`."""
    candidates = max(limit, CANDIDATES)
    by_meaning = await search_chunks(
        session, query_vector, model, candidates, documents, owner=owner
    )
    by_keyword = await search_keywords(session, question, model, candidates, documents, owner=owner)
    merged = fuse(by_meaning, by_keyword, limit)
    if trace:
        trace.ranked("meaning", by_meaning)
        trace.ranked("keywords", by_keyword)
        trace.ranked("merged", merged)
    return merged


async def find_passages(
    session: AsyncSession,
    question: str,
    query_vector: list[float],
    model: str,
    limit: int,
    reranker: Reranker | None = None,
    documents: Collection[UUID] | None = None,
    trace: Trace | None = None,
    *,
    owner: UUID | None,
) -> list[Hit]:
    """Searches both ways, then has the best candidates reranked. If that fails, or there is
    no reranker, the merged order is used, with a few more passages if it failed."""
    trace = trace or Trace()
    trace.versions["search"] = {
        "candidates": CANDIDATES,
        "smoothing": SMOOTHING,
        "keyword_weight": KEYWORD_WEIGHT,
        "rerank_candidates": RERANK_CANDIDATES,
        "passages": limit,
    }
    candidates = max(limit, RERANK_CANDIDATES) if reranker else limit
    with trace.timed("search"):
        hits = await search_both(
            session, question, query_vector, model, candidates, documents, trace, owner=owner
        )
    if reranker:
        trace.versions["rerank_model"] = reranker.model
        try:
            with trace.timed("rerank"):
                ranking = await reranker.rerank(question, hits)
        except RerankError as error:
            logger.warning("Using the merged order: %s", error)
            trace.rerank_error = str(error)
            limit = max(limit, UNRANKED_LIMIT)
        else:
            hits = ranking.hits
            trace.tokens["rerank"] = ranking.tokens
            trace.ranked("reranked", hits)
    return hits[:limit]


async def search_question(
    session: AsyncSession,
    embedder: Embedder,
    question: str,
    limit: int = DEFAULT_LIMIT,
    reranker: Reranker | None = None,
    documents: Collection[UUID] | None = None,
    trace: Trace | None = None,
    *,
    owner: UUID | None,
) -> list[Hit]:
    """The passages most likely to answer `question`, best first.

    Only `owner`'s documents are searched. None means everyone's, which is only for tools run
    by hand. `documents` narrows the search to those; None means all of them.
    """
    question = question.strip()
    if not question:
        raise ValueError("Ask a question to search for.")
    trace = trace or Trace()
    trace.versions["embedding_model"] = embedder.model
    with trace.timed("embed"):
        embedded = await embedder.embed([question], "query")
    trace.tokens["embed"] = embedded.tokens
    return await find_passages(
        session,
        question,
        embedded.vectors[0],
        embedder.model,
        limit,
        reranker,
        documents,
        trace,
        owner=owner,
    )


async def _main(question: str) -> None:
    engine = create_async_engine(get_settings().database_url)
    try:
        async with (
            VoyageEmbedder.from_settings() as embedder,
            VoyageReranker.from_settings() as reranker,
            AsyncSession(engine) as session,
        ):
            hits = await search_question(session, embedder, question, reranker=reranker, owner=None)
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
    except (EmbeddingError, SpendingLimitError, ValueError) as error:
        raise SystemExit(str(error)) from None
