"""Your conversations. Someone else's are treated as if they didn't exist, so that nobody can
find out whether they do."""

from collections import defaultdict
from datetime import datetime
from typing import Self
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, select, update

from app.conversations import MAX_TITLE_LENGTH
from app.db.models import Conversation, Document, Message, MessageCitation
from app.db.session import SessionDep
from app.logins import ConfirmedUser
from app.routes.documents import page_image
from app.text import StorableText

router = APIRouter(prefix="/conversations", tags=["conversations"])

NOT_FOUND = HTTPException(404, "This conversation doesn't exist any more")


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    pinned: bool
    updated_at: datetime


class CitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    number: int
    document_id: UUID | None  # empty once the document is deleted
    filename: str
    page_start: int | None
    page_end: int | None
    headings: list[str]  # section titles above the passage, outermost first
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
    note: StorableText | None = Field(default=None, max_length=2000)


class ConversationChanges(BaseModel):
    """What to change. Anything left out stays as it is."""

    title: StorableText | None = Field(default=None, max_length=MAX_TITLE_LENGTH)
    pinned: bool | None = None

    @field_validator("title")
    @classmethod
    def one_line(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = " ".join(value.split())
        if not value:
            raise ValueError("Give it a name")
        return value

    @model_validator(mode="after")
    def not_empty(self) -> Self:
        if self.title is None and self.pinned is None:
            raise ValueError("Say what to change")
        return self


class ConversationDetail(ConversationOut):
    document_ids: list[UUID]  # that it is limited to; empty means all
    messages: list[MessageOut]


@router.get("")
async def list_conversations(user: ConfirmedUser, session: SessionDep) -> list[ConversationOut]:
    """Every conversation, the one used last first."""
    conversations = await session.scalars(
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    )
    return [ConversationOut.model_validate(c) for c in conversations]


@router.get("/{conversation_id}", responses={404: {"description": "No such conversation"}})
async def read_conversation(
    conversation_id: UUID, user: ConfirmedUser, session: SessionDep
) -> ConversationDetail:
    conversation = await session.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user.id
        )
    )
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
    remaining = set(
        await session.scalars(
            select(Document.id).where(
                Document.id.in_(conversation.document_ids), Document.user_id == user.id
            )
        )
    )
    return ConversationDetail(
        id=conversation.id,
        title=conversation.title,
        pinned=conversation.pinned,
        updated_at=conversation.updated_at,
        document_ids=[i for i in conversation.document_ids if i in remaining],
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


@router.patch("/{conversation_id}", responses={404: {"description": "No such conversation"}})
async def change_conversation(
    conversation_id: UUID,
    changes: ConversationChanges,
    user: ConfirmedUser,
    session: SessionDep,
) -> ConversationOut:
    conversation = await session.scalar(
        update(Conversation)
        .where(Conversation.id == conversation_id, Conversation.user_id == user.id)
        .values(changes.model_dump(exclude_none=True))
        .returning(Conversation)
    )
    await session.commit()
    if conversation is None:
        raise NOT_FOUND
    return ConversationOut.model_validate(conversation)


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "No such conversation"}},
)
async def delete_conversation(
    conversation_id: UUID, user: ConfirmedUser, session: SessionDep
) -> None:
    deleted = await session.scalar(
        delete(Conversation)
        .where(Conversation.id == conversation_id, Conversation.user_id == user.id)
        .returning(Conversation.id)
    )
    await session.commit()
    if deleted is None:
        raise NOT_FOUND


@router.put(
    "/messages/{message_id}/feedback",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "No such answer"}},
)
async def give_feedback(
    message_id: UUID, feedback: Feedback, user: ConfirmedUser, session: SessionDep
) -> None:
    """Replaces any feedback given on this answer before."""
    note = (feedback.note or "").strip() or None
    saved = await session.scalar(
        update(Message)
        .where(
            Message.id == message_id,
            Message.answer.is_not(None),
            Message.conversation_id == Conversation.id,
            Conversation.user_id == user.id,
        )
        .values(
            helpful=feedback.helpful,
            feedback_note=note if feedback.helpful is not None else None,
        )
        .returning(Message.id)
    )
    await session.commit()
    if saved is None:
        raise HTTPException(404, "This answer doesn't exist any more")


@router.get(
    "/messages/{message_id}/citations/{number}/pages/{page}",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}}, "description": "The page as an image"},
        404: {"description": "No such source or page, or its document was deleted"},
    },
)
async def show_cited_page(
    message_id: UUID, number: int, page: int, user: ConfirmedUser, session: SessionDep
) -> Response:
    """A page of a cited document, with the cited passage highlighted where it is on it."""
    row = (
        await session.execute(
            select(MessageCitation.text, Document.sha256, Document.kind)
            .join(Document, Document.id == MessageCitation.document_id)
            .where(
                MessageCitation.message_id == message_id,
                MessageCitation.number == number,
                Document.user_id == user.id,
            )
        )
    ).one_or_none()
    await session.commit()  # gives the connection back while the page is drawn
    if row is None:
        raise HTTPException(404, "This source isn't available any more")
    return await page_image(row.sha256, row.kind, page, row.text)
