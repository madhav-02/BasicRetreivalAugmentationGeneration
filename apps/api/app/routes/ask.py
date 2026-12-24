"""Answers a question, streaming the answer to the browser as server-sent events.

The question and its answer are saved in a conversation, and a follow-up is first rewritten
as a full question using what was said before.

The browser receives, in order:
- one `saved` event with the ids of the conversation and the message;
- `text` events, each with the next piece of the answer, citations already renumbered;
- one `done` event with the finished answer, its citations and token counts. Its text
  replaces the pieces shown so far;
- or, if something goes wrong at any point, one `error` event, and the stream ends.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.conversations import (
    ConversationNotFoundError,
    load_history,
    save_answer,
    save_question,
)
from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.generation.answer import AnswerDone, AnswerText, stream_answer
from app.generation.llm import ChatModel, ModelError, OllamaModel
from app.generation.rewrite import rewrite_model, standalone_question
from app.retrieval.hybrid import search_question
from app.retrieval.rerank import Reranker, VoyageReranker
from app.routes.conversations import CitationOut

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ask"])

MAX_QUESTION_LENGTH = 2000


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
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


def make_embedder() -> AbstractAsyncContextManager[Embedder]:
    """Replaced in tests, so they never call Voyage."""
    return VoyageEmbedder.from_settings()


def make_reranker() -> AbstractAsyncContextManager[Reranker]:
    """Replaced in tests, like the embedder."""
    return VoyageReranker.from_settings()


def make_model() -> AbstractAsyncContextManager[ChatModel]:
    """Replaced in tests, so they never need Ollama."""
    return OllamaModel.from_settings()


def make_rewriter() -> AbstractAsyncContextManager[ChatModel]:
    """Replaced in tests, like the model."""
    return rewrite_model()


@router.post(
    "/ask",
    response_class=EventSourceResponse,
    responses={200: {"description": "Server-sent events: saved, text, then done or error"}},
)
async def ask(body: Question, request: Request) -> AsyncIterator[ServerSentEvent]:
    try:
        async with (
            make_embedder() as embedder,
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
            yield ServerSentEvent(event="saved", data=saved)

            question = await standalone_question(rewriter, body.question, history)
            passages = await search_question(
                session,
                embedder,
                question,
                reranker=reranker,
                documents=body.document_ids,
            )
            # Gives the database connection back while the model writes, which is slow.
            await session.commit()
            async for event in stream_answer(model, question, passages):
                if isinstance(event, AnswerText):
                    yield ServerSentEvent(event="text", data={"text": event.text})
                elif isinstance(event, AnswerDone):
                    answer = event.answer
                    await save_answer(session, message.id, answer, model.model)
                    await session.commit()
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
    except ConversationNotFoundError:
        message_text = "This conversation was deleted. Start a new one."
        yield ServerSentEvent(event="error", data={"message": message_text})
    except (EmbeddingError, ModelError) as error:
        # These messages are written for the user and never contain secrets.
        logger.warning("Question failed: %s", error)
        yield ServerSentEvent(event="error", data={"message": str(error)})
    except Exception:
        logger.exception("Question failed unexpectedly")
        yield ServerSentEvent(event="error", data={"message": "Something went wrong. Try again."})
