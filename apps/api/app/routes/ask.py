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
from contextlib import AbstractAsyncContextManager, aclosing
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
from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.generation.answer import (
    PROMPT_VERSION,
    AnswerDone,
    AnswerEvent,
    AnswerText,
    stream_answer,
)
from app.generation.llm import ChatModel, ModelError, OllamaModel
from app.generation.rewrite import rewrite_model, standalone_question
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


class Question(BaseModel):
    question: StorableText = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    conversation_id: UUID | None = None  # leave out to start a new one
    # Leave out to search every document.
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


def make_embedder(on_wait: Callable[[str], None]) -> AbstractAsyncContextManager[Embedder]:
    """Replaced in tests, so they never call Voyage."""
    return VoyageEmbedder.from_settings(patient=False, on_wait=on_wait)


def make_reranker() -> AbstractAsyncContextManager[Reranker]:
    """Replaced in tests, like the embedder."""
    return VoyageReranker.from_settings()


def make_model() -> AbstractAsyncContextManager[ChatModel]:
    """Replaced in tests, so they never need Ollama."""
    return OllamaModel.from_settings()


def make_rewriter() -> AbstractAsyncContextManager[ChatModel]:
    """Replaced in tests, like the model."""
    return rewrite_model()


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


@router.post(
    "/ask",
    response_class=EventSourceResponse,
    responses={200: {"description": "Server-sent events: saved, text, then done or error"}},
)
async def ask(body: Question, request: Request) -> AsyncIterator[ServerSentEvent]:
    notices: asyncio.Queue[str] = asyncio.Queue()
    try:
        async with (
            make_embedder(notices.put_nowait) as embedder,
            make_reranker() as reranker,
            make_model() as model,
            make_rewriter() as rewriter,
            AsyncSession(request.app.state.engine, expire_on_commit=False) as session,
        ):
            # Saved first, so the question isn't lost if answering it fails or is stopped.
            message = await save_question(session, body.question, body.conversation_id)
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
            trace.versions |= {"answer_model": model.model, "prompt": PROMPT_VERSION}
            try:
                question = await standalone_question(rewriter, body.question, history, trace)
                trace.question = question
                search = asyncio.create_task(
                    search_question(
                        session,
                        embedder,
                        question,
                        reranker=reranker,
                        documents=body.document_ids,
                        trace=trace,
                    )
                )
                async with aclosing(_notices_during(search, notices)) as waiting:
                    async for notice in waiting:
                        yield ServerSentEvent(event="status", data={"message": notice})
                passages = await search
                trace.given(passages)
                if passages:
                    yield ServerSentEvent(event="status", data={"message": READING_NOTICE})
                # Gives the database connection back while the model writes, which is slow.
                await session.commit()
                # Closed right away when you stop it, so the trace is complete when it is saved.
                async with aclosing(_timed_answer(model, question, passages, trace)) as events:
                    async for event in events:
                        if isinstance(event, AnswerText):
                            yield ServerSentEvent(event="text", data={"text": event.text})
                        elif isinstance(event, AnswerDone):
                            answer = event.answer
                            await save_answer(session, message.id, answer, model.model)
                            await session.commit()
                            trace.outcome = "answered"
                            done = AnswerOut(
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
                            yield ServerSentEvent(event="done", data=done)
            except Exception as error:
                trace.outcome = "failed"
                # Other errors could mention anything, so only what kind it was is kept.
                expected = isinstance(error, EmbeddingError | ModelError | SpendingLimitError)
                trace.error = str(error) if expected else type(error).__name__
                raise
            finally:
                await _save_trace(session, saved.message_id, trace)
    except ConversationNotFoundError:
        message_text = "This conversation was deleted. Start a new one."
        yield ServerSentEvent(event="error", data={"message": message_text})
    except (EmbeddingError, SpendingLimitError, ModelError) as error:
        # These messages are written for the user and never contain secrets.
        # Not in the log, though, where nothing a provider replied belongs.
        logger.warning("Question failed: %s", type(error).__name__)
        yield ServerSentEvent(event="error", data={"message": str(error)})
    except Exception:
        logger.exception("Question failed unexpectedly")
        yield ServerSentEvent(event="error", data={"message": "Something went wrong. Try again."})
