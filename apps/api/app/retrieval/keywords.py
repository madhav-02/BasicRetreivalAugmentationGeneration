"""Finds passages that share words with a question.

Searching by meaning (see search.py) can miss exact names, codes and numbers, because it
compares what texts are about, not what they say. This finds those, but not other wordings
of the same thing, so the two work best together.

A passage scores more for each of the question's words it contains, how often it has them,
and how rare they are: "GNMT" says far more about what is wanted than "form" does.
"""

import asyncio
import re
import sys
from collections.abc import Collection
from uuid import UUID

from sqlalchemy import Float, Uuid, bindparam, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db.models import Chunk, Document
from app.retrieval.search import DEFAULT_LIMIT, Hit
from app.settings import get_settings

# The same characters that the index turns into spaces (see passage_words in migration 0004).
JOINERS = re.compile(r"[-/.\u2010\u2011\u2013\u2014]")

# Each term is one word of the question. A code such as PR.DS-11 has several parts, which
# must appear together and in order. Words like "the" and "how" become empty terms, which
# match nothing.
#
# Postgres's own score, ts_rank, ignores how rare a word is, so each term is weighted by
# that here. The weight is the one used by BM25, the standard formula for keyword search.
SCORES = """
WITH terms AS (
    SELECT DISTINCT phraseto_tsquery('english', word) AS term
    FROM unnest(CAST(:words AS text[])) AS word
), searchable AS (
    SELECT chunks.id, chunks.words
    FROM chunks JOIN documents ON documents.id = chunks.document_id
    WHERE documents.status = 'ready' AND chunks.embedding_model = :model
    AND (CAST(:owner AS uuid) IS NULL OR documents.user_id = CAST(:owner AS uuid))
    AND (CAST(:documents AS uuid[]) IS NULL OR documents.id = ANY(CAST(:documents AS uuid[])))
), matches AS (
    SELECT terms.term, searchable.id, ts_rank(searchable.words, terms.term) AS frequency
    FROM terms JOIN searchable ON searchable.words @@ terms.term
), rarity AS (
    SELECT term, ln(1 + ((SELECT count(*) FROM searchable) - count(*) + 0.5)
                        / (count(*) + 0.5)) AS weight
    FROM matches GROUP BY term
)
SELECT id, sum(weight * frequency) AS score
FROM matches JOIN rarity USING (term)
GROUP BY id
ORDER BY score DESC, id
LIMIT :limit
"""


async def search_keywords(
    session: AsyncSession,
    question: str,
    model: str,
    limit: int = DEFAULT_LIMIT,
    documents: Collection[UUID] | None = None,
    *,
    owner: UUID | None,
) -> list[Hit]:
    """Up to `limit` passages with words from `question`, best first.

    Looks through the same passages as search by meaning: those embedded by `model`, in
    documents of `owner` that are ready, and only in `documents` if given. The scores of the
    two searches can't be compared.
    """
    words = [JOINERS.sub(" ", word) for word in question.split()]
    scores = (
        text(SCORES)
        .bindparams(
            bindparam("words", words),
            bindparam("documents", None if documents is None else [str(d) for d in documents]),
            owner=None if owner is None else str(owner),
            model=model,
            limit=limit,
        )
        .columns(id=Uuid, score=Float)
        .subquery()
    )
    rows = await session.execute(
        select(Chunk, Document.filename, scores.c.score)
        .join(scores, scores.c.id == Chunk.id)
        .join(Document, Document.id == Chunk.document_id)
        .order_by(scores.c.score.desc(), Chunk.id)
    )
    return [Hit.of(chunk, filename, score) for chunk, filename, score in rows]


async def _main(question: str) -> None:
    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    try:
        async with AsyncSession(engine) as session:
            hits = await search_keywords(session, question, settings.embedding_model, owner=None)
    finally:
        await engine.dispose()
    if not hits:
        print("No passage has any of those words.")
    for rank, hit in enumerate(hits, 1):
        print(hit.describe(rank))


if __name__ == "__main__":
    # Try it: python -m app.retrieval.keywords "PR.DS-11"
    asyncio.run(_main(" ".join(sys.argv[1:])))
