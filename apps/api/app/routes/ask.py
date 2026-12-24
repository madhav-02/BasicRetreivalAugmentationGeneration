"""Answers a question, streaming the answer to the browser as server-sent events.

The browser receives, in order:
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

from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.generation.answer import AnswerDone, AnswerText, stream_answer
from app.generation.llm import ChatModel, ModelError, OllamaModel
from app.retrieval.hybrid import search_question

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ask"])

MAX_QUESTION_LENGTH = 2000


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)

    @field_validator("question")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Ask a question")
        return value


class CitationOut(BaseModel):
    number: int
    chunk_id: UUID
    document_id: UUID
    filename: str
    page_start: int | None
    page_end: int | None


class AnswerOut(BaseModel):
    text: str
    found: bool
    citations: list[CitationOut]
    input_tokens: int
    output_tokens: int


def make_embedder() -> AbstractAsyncContextManager[Embedder]:
    """Replaced in tests, so they never call Voyage."""
    return VoyageEmbedder.from_settings()


def make_model() -> AbstractAsyncContextManager[ChatModel]:
    """Replaced in tests, so they never need Ollama."""
    return OllamaModel.from_settings()


@router.post(
    "/ask",
    response_class=EventSourceResponse,
    responses={200: {"description": "Server-sent events: text, then done or error"}},
)
async def ask(body: Question, request: Request) -> AsyncIterator[ServerSentEvent]:
    try:
        async with (
            make_embedder() as embedder,
            make_model() as model,
            AsyncSession(request.app.state.engine) as session,
        ):
            passages = await search_question(session, embedder, body.question)
            async for event in stream_answer(model, body.question, passages):
                if isinstance(event, AnswerText):
                    yield ServerSentEvent(event="text", data={"text": event.text})
                elif isinstance(event, AnswerDone):
                    answer = event.answer
                    done = AnswerOut(
                        text=answer.text,
                        found=answer.found,
                        citations=[
                            CitationOut(
                                number=c.number,
                                chunk_id=c.passage.chunk_id,
                                document_id=c.passage.document_id,
                                filename=c.passage.filename,
                                page_start=c.passage.page_start,
                                page_end=c.passage.page_end,
                            )
                            for c in answer.citations
                        ],
                        input_tokens=answer.input_tokens,
                        output_tokens=answer.output_tokens,
                    )
                    yield ServerSentEvent(event="done", data=done)
    except (EmbeddingError, ModelError) as error:
        # These messages are written for the user and never contain secrets.
        logger.warning("Question failed: %s", error)
        yield ServerSentEvent(event="error", data={"message": str(error)})
    except Exception:
        logger.exception("Question failed unexpectedly")
        yield ServerSentEvent(event="error", data={"message": "Something went wrong. Try again."})
