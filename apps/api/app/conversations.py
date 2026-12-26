"""Saves questions and answers, so a conversation can be reopened and continued."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation, Document, Message, MessageCitation
from app.generation.answer import PROMPT_VERSION, Answer
from app.generation.rewrite import MAX_EXCHANGES, Exchange

MAX_TITLE_LENGTH = 80


class ConversationNotFoundError(Exception):
    pass


def make_title(question: str) -> str:
    """The start of the first question, cut between words where possible."""
    title = " ".join(question.split())
    if len(title) <= MAX_TITLE_LENGTH:
        return title
    cut = title[: MAX_TITLE_LENGTH - 1]
    return (cut.rsplit(" ", 1)[0] or cut) + "…"


async def save_question(
    session: AsyncSession,
    user_id: UUID,
    question: str,
    conversation_id: UUID | None,
    document_ids: Sequence[UUID] = (),
    retry_of: UUID | None = None,
) -> Message:
    """Adds a question to one of this person's conversations, or starts a new one with it.

    The conversation remembers `document_ids`, the documents it is limited to. The question
    takes the place of `retry_of`, unless that was answered after all.
    """
    if conversation_id is None:
        conversation = Conversation(
            user_id=user_id, title=make_title(question), document_ids=list(document_ids)
        )
        session.add(conversation)
        await session.flush()
        conversation_id = conversation.id
    else:
        found = await session.scalar(
            update(Conversation)
            .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
            .values(updated_at=func.now(), document_ids=list(document_ids))
            .returning(Conversation.id)
        )
        if found is None:
            raise ConversationNotFoundError
    if retry_of is not None:
        await session.execute(
            delete(Message).where(
                Message.id == retry_of,
                Message.conversation_id == conversation_id,
                Message.answer.is_(None),
            )
        )
    message = Message(conversation_id=conversation_id, question=question)
    session.add(message)
    await session.flush()
    return message


async def load_history(session: AsyncSession, message: Message) -> list[Exchange]:
    """The last few answered questions before `message`, oldest first."""
    rows = await session.execute(
        select(Message.question, Message.answer)
        .where(
            Message.conversation_id == message.conversation_id,
            Message.id < message.id,
            Message.answer.is_not(None),
        )
        .order_by(Message.id.desc())
        .limit(MAX_EXCHANGES)
    )
    return [Exchange(question, answer or "") for question, answer in reversed(rows.all())]


async def save_answer(session: AsyncSession, message_id: UUID, answer: Answer, model: str) -> None:
    """Does nothing if the conversation was deleted while the answer was being written."""
    saved = await session.scalar(
        update(Message)
        .where(Message.id == message_id)
        .values(
            answer=answer.text,
            found=answer.found,
            answer_model=model,
            prompt_version=PROMPT_VERSION,
        )
        .returning(Message.id)
    )
    if saved is None or not answer.citations:
        return
    # A document can be deleted in the meantime too, which must not lose the answer. The
    # lock stops that from happening between this check and saving the citations.
    documents = set(
        await session.scalars(
            select(Document.id)
            .where(Document.id.in_({c.passage.document_id for c in answer.citations}))
            .with_for_update(read=True, key_share=True)
        )
    )
    await session.execute(
        insert(MessageCitation),
        [
            {
                "message_id": message_id,
                "number": c.number,
                "document_id": (
                    c.passage.document_id if c.passage.document_id in documents else None
                ),
                "filename": c.passage.filename,
                "page_start": c.passage.page_start,
                "page_end": c.passage.page_end,
                "headings": c.passage.headings,
                "text": c.passage.text,
            }
            for c in answer.citations
        ],
    )
