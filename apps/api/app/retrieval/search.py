"""Finds the stored passages whose meaning is closest to a question's.

The search compares the question's embedding with every passage's: exact, so it never
misses a match. At personal scale that is fast. An index that trades a little accuracy for
speed is only worth adding if measured search time grows past 200 ms.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk, Document, DocumentStatus


@dataclass(frozen=True)
class Hit:
    chunk_id: UUID
    document_id: UUID
    filename: str
    text: str
    headings: list[str]
    page_start: int | None
    page_end: int | None
    # Cosine similarity: 1 means the same direction (same meaning), 0 means unrelated.
    score: float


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
    return [
        Hit(
            chunk_id=chunk.id,
            document_id=chunk.document_id,
            filename=filename,
            text=chunk.text,
            headings=chunk.headings,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            score=1 - float(distance_value),
        )
        for chunk, filename, distance_value in rows
    ]
