"""Shows how an answer was made (see app/tracing.py)."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.db.models import Chunk, Conversation, Document, Message, QueryTrace
from app.db.session import SessionDep
from app.logins import ConfirmedUser

router = APIRouter(prefix="/conversations/messages", tags=["traces"])


class PlaceOut(BaseModel):
    """Where a passage came in one of the lists. Scores of different lists can't be compared."""

    place: int
    score: float


class CandidateOut(BaseModel):
    chunk_id: UUID
    filename: str
    page_start: int | None
    page_end: int | None
    meaning: PlaceOut | None = None
    keywords: PlaceOut | None = None
    merged: PlaceOut | None = None
    reranked: PlaceOut | None = None
    passage: int | None = None  # its number among those the model read
    citation: int | None = None  # its number in the answer
    # Empty if the document was deleted or indexed again since.
    headings: list[str] = []
    text: str | None = None


class TraceOut(BaseModel):
    conversation_id: UUID
    question: str  # as it was typed
    answer: str | None
    found: bool | None
    helpful: bool | None
    feedback_note: str | None
    asked_at: datetime
    outcome: str  # answered, failed or stopped
    error: str | None
    searched_question: str | None  # differs from what was typed for a follow-up
    # Names of the documents the search was kept to, without any deleted since. Empty for all.
    documents: list[str] | None
    candidates: list[CandidateOut]
    removed_citations: list[int]
    rerank_error: str | None
    timings_ms: dict[str, int]
    tokens: dict[str, int]
    cost_usd: float | None
    versions: dict[str, object]


@router.get("/{message_id}/trace", responses={404: {"description": "No trace of this answer"}})
async def read_trace(message_id: UUID, user: ConfirmedUser, session: SessionDep) -> TraceOut:
    row = (
        await session.execute(
            select(Message, QueryTrace)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .join(QueryTrace, QueryTrace.message_id == Message.id, isouter=True)
            .where(Message.id == message_id, Conversation.user_id == user.id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "This answer doesn't exist any more")
    message, trace = row
    if trace is None:
        raise HTTPException(404, "There is no record of how this answer was made")

    chunks = {
        chunk.id: chunk
        for chunk in await session.execute(
            select(Chunk.id, Chunk.headings, Chunk.text).where(
                Chunk.id.in_([UUID(c["chunk_id"]) for c in trace.candidates])
            )
        )
    }
    candidates = []
    for saved in trace.candidates:
        candidate = CandidateOut.model_validate(saved)
        if chunk := chunks.get(candidate.chunk_id):
            candidate.headings, candidate.text = chunk.headings, chunk.text
        candidates.append(candidate)
    documents = None
    if trace.document_ids is not None:
        documents = list(
            await session.scalars(
                select(Document.filename)
                .where(Document.id.in_(trace.document_ids), Document.user_id == user.id)
                .order_by(Document.filename)
            )
        )
    return TraceOut(
        conversation_id=message.conversation_id,
        question=message.question,
        answer=message.answer,
        found=message.found,
        helpful=message.helpful,
        feedback_note=message.feedback_note,
        asked_at=message.created_at,
        outcome=trace.outcome,
        error=trace.error,
        searched_question=trace.question,
        documents=documents,
        candidates=candidates,
        removed_citations=trace.removed_citations,
        rerank_error=trace.rerank_error,
        timings_ms=trace.timings_ms,
        tokens=trace.tokens,
        cost_usd=None if trace.cost_usd is None else float(trace.cost_usd),
        versions=trace.versions,
    )
