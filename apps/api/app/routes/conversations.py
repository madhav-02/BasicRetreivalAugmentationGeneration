from collections import defaultdict
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update

from app.db.models import Conversation, Message, MessageCitation
from app.db.session import SessionDep

router = APIRouter(prefix="/conversations", tags=["conversations"])

NOT_FOUND = HTTPException(404, "This conversation doesn't exist any more")


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    updated_at: datetime


class CitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    number: int
    document_id: UUID | None  # empty once the document is deleted
    filename: str
    page_start: int | None
    page_end: int | None
    text: str


class MessageOut(BaseModel):
    id: UUID
    question: str
    answer: str | None  # empty if it was stopped or failed
    found: bool | None
    citations: list[CitationOut]
    helpful: bool | None
    feedback_note: str | None


class Feedback(BaseModel):
    helpful: bool | None  # empty takes it back
    note: str | None = Field(default=None, max_length=2000)


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


@router.get("")
async def list_conversations(session: SessionDep) -> list[ConversationOut]:
    """Every conversation, the one used last first."""
    conversations = await session.scalars(
        select(Conversation).order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    )
    return [ConversationOut.model_validate(c) for c in conversations]


@router.get("/{conversation_id}", responses={404: {"description": "No such conversation"}})
async def read_conversation(conversation_id: UUID, session: SessionDep) -> ConversationDetail:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None:
        raise NOT_FOUND
    messages = await session.scalars(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
    )
    citations = defaultdict(list)
    for citation in await session.scalars(
        select(MessageCitation)
        .join(Message, Message.id == MessageCitation.message_id)
        .where(Message.conversation_id == conversation_id)
        .order_by(MessageCitation.number)
    ):
        citations[citation.message_id].append(CitationOut.model_validate(citation))
    return ConversationDetail(
        id=conversation.id,
        title=conversation.title,
        updated_at=conversation.updated_at,
        messages=[
            MessageOut(
                id=m.id,
                question=m.question,
                answer=m.answer,
                found=m.found,
                citations=citations[m.id],
                helpful=m.helpful,
                feedback_note=m.feedback_note,
            )
            for m in messages
        ],
    )


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "No such conversation"}},
)
async def delete_conversation(conversation_id: UUID, session: SessionDep) -> None:
    deleted = await session.scalar(
        delete(Conversation).where(Conversation.id == conversation_id).returning(Conversation.id)
    )
    await session.commit()
    if deleted is None:
        raise NOT_FOUND


@router.put(
    "/messages/{message_id}/feedback",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "No such answer"}},
)
async def give_feedback(message_id: UUID, feedback: Feedback, session: SessionDep) -> None:
    """Replaces any feedback given on this answer before."""
    note = (feedback.note or "").strip() or None
    saved = await session.scalar(
        update(Message)
        .where(Message.id == message_id, Message.answer.is_not(None))
        .values(
            helpful=feedback.helpful,
            feedback_note=note if feedback.helpful is not None else None,
        )
        .returning(Message.id)
    )
    await session.commit()
    if saved is None:
        raise HTTPException(404, "This answer doesn't exist any more")
