"""Finds the stored passages whose meaning is closest to a question's.

The search compares the question's embedding with every passage's: exact, so it never
misses a match. At personal scale that is fast. An index that trades a little accuracy for
speed is only worth adding if measured search time grows past 200 ms.
"""

import asyncio
import sys
from dataclasses import dataclass
from typing import Self
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db.models import Chunk, Document, DocumentStatus
from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.settings import get_settings

# How many passages a search returns. The answer step will narrow these down later.
DEFAULT_LIMIT = 8


@dataclass(frozen=True)
class Hit:
    chunk_id: UUID
    document_id: UUID
    filename: str
    text: str
    headings: list[str]
    page_start: int | None
    page_end: int | None
    # How well it matched. In a search by meaning this is cosine similarity: 1 means the
    # same direction (same meaning), 0 means unrelated.
    score: float

    @classmethod
    def of(cls, chunk: Chunk, filename: str, score: float) -> Self:
        return cls(
            chunk_id=chunk.id,
            document_id=chunk.document_id,
            filename=filename,
            text=chunk.text,
            headings=chunk.headings,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            score=score,
        )

    def describe(self, rank: int) -> str:
        """Two lines for trying a search out in the terminal."""
        where = " > ".join(self.headings) or "(no heading)"
        preview = " ".join(self.text.split())[:160]
        source = f"{self.filename}, page {self.page_start}, {where}"
        return f"{rank}. {self.score:.3f}  {source}\n   {preview}"


async def search_chunks(
    session: AsyncSession, query_vector: list[float], model: str, limit: int
) -> list[Hit]:
    """The `limit` passages closest to `query_vector`, best first.

    Only passages embedded by `model` are compared: numbers from different models mean
    different things. Documents that are still being indexed, or failed, are left out.
    """
    distance = Chunk.embedding.cosine_distance(query_vector)
    rows = await session.execute(
        select(Chunk, Document.filename, distance.label("distance"))
        .join(Document, Chunk.document_id == Document.id)
        .where(Document.status == DocumentStatus.READY, Chunk.embedding_model == model)
        .order_by(distance, Chunk.id)
        .limit(limit)
    )
    return [Hit.of(chunk, filename, 1 - float(d)) for chunk, filename, d in rows]


async def search_question(
    session: AsyncSession, embedder: Embedder, question: str, limit: int = DEFAULT_LIMIT
) -> list[Hit]:
    """The passages most likely to answer `question`, best first."""
    question = question.strip()
    if not question:
        raise ValueError("Ask a question to search for.")
    embedded = await embedder.embed([question], "query")
    return await search_chunks(session, embedded.vectors[0], embedder.model, limit)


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
    # Try it: python -m app.retrieval.search "How many days off do I get?"
    try:
        asyncio.run(_main(" ".join(sys.argv[1:])))
    except (EmbeddingError, ValueError) as error:
        raise SystemExit(str(error)) from None
