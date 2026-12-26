"""Answers a question, streaming the answer to the browser as server-sent events.

The question and its answer are saved in a conversation, and a follow-up is first rewritten
as a full question using what was said before.

The browser receives, in order:
- one `saved` event with the ids of the conversation and the message;
- `status` events with a `message`, when there is something to say before the answer starts;
- `text` events, each with the next piece of the answer, citations already renumbered;
- one `done` event with the finished answer, its citations and token counts. Its text
  replaces the pieces shown so far;
- or, if something goes wrong at any point, one `error` event, and the stream ends.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, aclosing, asynccontextmanager
from dataclasses import dataclass
from typing import Self
from uuid import UUID

import anyio
from fastapi import APIRouter, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.budget import SpendingLimitError
from app.conversations import (
    ConversationNotFoundError,
    load_history,
    save_answer,
    save_question,
)
from app.db.models import Message
from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.generation.answer import (
    PROMPT_VERSION,
    Answer,
    AnswerDone,
    AnswerEvent,
    AnswerText,
    stream_answer,
)
from app.generation.llm import ChatModel, ModelError
from app.generation.models import answer_model
from app.generation.rewrite import Exchange, rewrite_model, standalone_question
from app.logins import ConfirmedUser
from app.retrieval.hybrid import search_question
from app.retrieval.rerank import Reranker, VoyageReranker
from app.retrieval.search import Hit
from app.routes.conversations import CitationOut
from app.text import StorableText
from app.tracing import Trace

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ask"])

MAX_QUESTION_LENGTH = 2000

# Saving how an answer was made must never hold anything up for longer than this.
TRACE_TIMEOUT_SECONDS = 5

READING_NOTICE = "Reading what was found…"

# These errors' messages are written for the user and never contain secrets.
EXPLAINED = (EmbeddingError, SpendingLimitError, ModelError)


class Question(BaseModel):
    question: StorableText = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    conversation_id: UUID | None = None  # leave out to start a new one
    retry_of: UUID | None = None  # an unanswered question that this one replaces
    # Leave out to search every document of yours.
    document_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=1000)

    @field_validator("question")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Ask a question")
        return value


class SavedOut(BaseModel):
    conversation_id: UUID
    message_id: UUID


class AnswerOut(BaseModel):
    text: str
    found: bool
    citations: list[CitationOut]
    input_tokens: int
    output_tokens: int

    @classmethod
    def of(cls, answer: Answer) -> Self:
        return cls(
            text=answer.text,
            found=answer.found,
            citations=[
                CitationOut(
                    number=c.number,
                    document_id=c.passage.document_id,
                    filename=c.passage.filename,
                    page_start=c.passage.page_start,
                    page_end=c.passage.page_end,
                    headings=c.passage.headings,
                    text=c.passage.text,
                )
                for c in answer.citations
            ],
            input_tokens=answer.input_tokens,
            output_tokens=answer.output_tokens,
        )


def make_embedder(
    user_id: UUID, on_wait: Callable[[str], None]
) -> AbstractAsyncContextManager[Embedder]:
    """Replaced in tests, so they never call Voyage."""
    return VoyageEmbedder.from_settings(user_id=user_id, patient=False, on_wait=on_wait)


def make_reranker(user_id: UUID) -> AbstractAsyncContextManager[Reranker]:
    """Replaced in tests, like the embedder."""
    return VoyageReranker.from_settings(user_id=user_id)


def make_model() -> AbstractAsyncContextManager[ChatModel]:
    """Replaced in tests, so they never need a real model."""
    return answer_model()


def make_rewriter() -> AbstractAsyncContextManager[ChatModel]:
    """Replaced in tests, like the model."""
    return rewrite_model()


@dataclass(frozen=True)
class Tools:
    """What answering one question needs. `notices` are the embedder's, for the user."""

    embedder: Embedder
    reranker: Reranker
    model: ChatModel
    rewriter: ChatModel
    notices: asyncio.Queue[str]


@asynccontextmanager
async def _open_tools(user_id: UUID) -> AsyncIterator[Tools]:
    notices: asyncio.Queue[str] = asyncio.Queue()
    async with (
        make_embedder(user_id, notices.put_nowait) as embedder,
        make_reranker(user_id) as reranker,
        make_model() as model,
        make_rewriter() as rewriter,
    ):
        yield Tools(embedder, reranker, model, rewriter, notices)


async def _timed_answer(
    model: ChatModel, question: str, passages: list[Hit], trace: Trace
) -> AsyncGenerator[AnswerEvent]:
    """`stream_answer`, noted down in the trace."""
    with trace.timed("answer"):
        async for event in stream_answer(model, question, passages):
            if isinstance(event, AnswerText):
                trace.first_text()
            else:
                answer = event.answer
                trace.tokens["answer_in"] = answer.input_tokens
                trace.tokens["answer_out"] = answer.output_tokens
                trace.removed_citations = answer.invalid_citations
                for citation in answer.citations:
                    trace.cited(citation.number, citation.passage)
            yield event


async def _notices_during(
    work: asyncio.Task[list[Hit]], notices: asyncio.Queue[str]
) -> AsyncGenerator[str]:
    """Passes notices on as they come, until the work is done. Stopping early stops the work."""
    try:
        while not work.done():
            notice = asyncio.create_task(notices.get())
            await asyncio.wait({work, notice}, return_when=asyncio.FIRST_COMPLETED)
            if notice.done():
                yield notice.result()
            else:
                notice.cancel()
    finally:
        if not work.done():
            work.cancel()
            # It uses the database session, which must be free again before anything else.
            with anyio.CancelScope(shield=True):
                await asyncio.wait({work})


async def _save_trace(session: AsyncSession, message_id: UUID, trace: Trace) -> None:
    """Never fails: an answer is worth more than the record of how it was made."""
    logger.info(
        "Question %s %s",
        message_id,
        trace.outcome,
        extra={"fields": {**trace.timings_ms, "tokens": trace.tokens}},
    )
    # Shielded, because this also runs when you stop an answer, which cancels everything else.
    with anyio.move_on_after(TRACE_TIMEOUT_SECONDS, shield=True):
        try:
            await session.rollback()  # whatever was unfinished when it failed or was stopped
            await trace.save(session, message_id)
            await session.commit()
        except Exception:
            logger.exception("The trace could not be saved")


async def _answer(
    session: AsyncSession,
    tools: Tools,
    user_id: UUID,
    message: Message,
    history: list[Exchange],
    trace: Trace,
) -> AsyncGenerator[ServerSentEvent]:
    """Searches, writes the answer and saves it, sending each step to the browser."""
    question = await standalone_question(tools.rewriter, message.question, history, trace)
    trace.question = question
    search = asyncio.create_task(
        search_question(
            session,
            tools.embedder,
            question,
            reranker=tools.reranker,
            documents=trace.document_ids,
            owner=user_id,
            trace=trace,
        )
    )
    async with aclosing(_notices_during(search, tools.notices)) as waiting:
        async for notice in waiting:
            yield _status(notice)
    passages = await search
    trace.given(passages)
    if passages:
        yield _status(READING_NOTICE)
    # Gives the database connection back while the model writes, which is slow.
    await session.commit()
    # Closed right away when you stop it, so the trace is complete when it is saved.
    async with aclosing(_timed_answer(tools.model, question, passages, trace)) as events:
        async for event in events:
            if isinstance(event, AnswerText):
                yield ServerSentEvent(event="text", data={"text": event.text})
            elif isinstance(event, AnswerDone):
                await save_answer(session, message.id, event.answer, tools.model.model)
                await session.commit()
                trace.outcome = "answered"
                yield ServerSentEvent(event="done", data=AnswerOut.of(event.answer))


async def _traced_answer(
    session: AsyncSession,
    tools: Tools,
    user_id: UUID,
    message: Message,
    history: list[Exchange],
    trace: Trace,
) -> AsyncGenerator[ServerSentEvent]:
    """`_answer`, with its trace saved however it ends: answered, failed or stopped."""
    message_id = message.id  # still readable if the session fails
    try:
        async with aclosing(_answer(session, tools, user_id, message, history, trace)) as events:
            async for event in events:
                yield event
    except Exception as error:
        trace.outcome = "failed"
        # Other errors could mention anything, so only what kind it was is kept.
        trace.error = str(error) if isinstance(error, EXPLAINED) else type(error).__name__
        raise
    finally:
        await _save_trace(session, message_id, trace)


def _status(message: str) -> ServerSentEvent:
    return ServerSentEvent(event="status", data={"message": message})


def _error(message: str) -> ServerSentEvent:
    return ServerSentEvent(event="error", data={"message": message})


@router.post(
    "/ask",
    response_class=EventSourceResponse,
    responses={200: {"description": "Server-sent events: saved, text, then done or error"}},
)
async def ask(
    body: Question, request: Request, user: ConfirmedUser
) -> AsyncIterator[ServerSentEvent]:
    try:
        async with (
            _open_tools(user.id) as tools,
            AsyncSession(request.app.state.engine, expire_on_commit=False) as session,
        ):
            # Saved first, so the question isn't lost if answering it fails or is stopped.
            message = await save_question(
                session,
                user.id,
                body.question,
                body.conversation_id,
                body.document_ids or [],
                retry_of=body.retry_of,
            )
            history = await load_history(session, message)
            await session.commit()
            saved = SavedOut(conversation_id=message.conversation_id, message_id=message.id)
            logger.info(
                "Question %s asked",
                saved.message_id,
                extra={"fields": {"conversation": saved.conversation_id}},
            )
            yield ServerSentEvent(event="saved", data=saved)

            trace = Trace(document_ids=body.document_ids)
            trace.versions |= {"answer_model": tools.model.model, "prompt": PROMPT_VERSION}
            async with aclosing(
                _traced_answer(session, tools, user.id, message, history, trace)
            ) as events:
                async for event in events:
                    yield event
    except ConversationNotFoundError:
        yield _error("This conversation was deleted. Start a new one.")
    except EXPLAINED as error:
        # Not in the log, though, where nothing a provider replied belongs.
        logger.warning("Question failed: %s", type(error).__name__)
        yield _error(str(error))
    except Exception:
        logger.exception("Question failed unexpectedly")
        yield _error("Something went wrong. Try again.")
