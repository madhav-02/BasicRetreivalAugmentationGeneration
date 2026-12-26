"""Finds the stored passages whose meaning is closest to a question's.

The search compares the question's embedding with every passage's: exact, so it never
misses a match. At personal scale that is fast. An index that trades a little accuracy for
speed is only worth adding if measured search time grows past 200 ms.

The app itself searches by exact words too, and merges the results: see hybrid.py.
"""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Self
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk, Document, DocumentStatus

# How many passages a search returns, all of which the model reads. On the test questions,
# everything needed was in the first 5. More only slows the model down and distracts it.
DEFAULT_LIMIT = 5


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
    # same direction (same meaning), 0 means unrelated. Other searches have their own scales.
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
        page = f"page {self.page_start}, " if self.page_start else ""
        source = f"{self.filename}, {page}{where}"
        return f"{rank}. {self.score:.3f}  {source}\n   {preview}"


async def search_chunks(
    session: AsyncSession,
    query_vector: list[float],
    model: str,
    limit: int,
    documents: Collection[UUID] | None = None,
    *,
    owner: UUID | None,
) -> list[Hit]:
    """The `limit` passages closest to `query_vector`, best first.

    Only passages embedded by `model` are compared: numbers from different models mean
    different things. Documents that are still being indexed, or failed, are left out.
    Only `owner`'s documents are searched. None means everyone's, which is only for tools run
    by hand. `documents` narrows the search to those; None means all of them.
    """
    distance = Chunk.embedding.cosine_distance(query_vector)
    query = (
        select(Chunk, Document.filename, distance.label("distance"))
        .join(Document, Chunk.document_id == Document.id)
        .where(Document.status == DocumentStatus.READY, Chunk.embedding_model == model)
        .order_by(distance, Chunk.id)
        .limit(limit)
    )
    if owner is not None:
        query = query.where(Document.user_id == owner)
    if documents is not None:
        query = query.where(Document.id.in_(documents))
    rows = await session.execute(query)
    return [Hit.of(chunk, filename, 1 - float(d)) for chunk, filename, d in rows]
