"""Turns text into embeddings: lists of numbers where similar meanings get similar numbers.

Passages are embedded once, when a document is ingested. Each question is embedded when it
is asked, and the passages with the closest embeddings are the best search matches.
"""

import asyncio
import random
import sys
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Literal, Protocol, Self
from uuid import UUID

import httpx2

from app.budget import Budget, DailyBudget, SpendingLimitError
from app.db.models import EMBEDDING_DIMENSIONS
from app.ingestion.chunking import estimate_tokens
from app.settings import get_settings
from app.voyage import API_URL, OUTAGES, RATE_LIMITED, no_reply, refused

MAX_TEXTS_PER_REQUEST = 1000  # Voyage's limit
TIMEOUT = httpx2.Timeout(60, connect=10)
# One question is answered in under a second, so a longer wait means that something is wrong.
QUESTION_TIMEOUT = httpx2.Timeout(10, connect=5)

# Rate limits and server trouble usually pass within a minute, so retries wait 2, 4, 8,
# 16, 32 and then 60 seconds, about two minutes in all. Other errors won't fix themselves.
MAX_ATTEMPTS = 7
MAX_WAIT_SECONDS = 60
# About ten minutes. An outage can last that long, and giving up on a document throws away
# the minutes spent reading it and the passages already paid for.
PATIENT_ATTEMPTS = 15
# With someone waiting for an answer, it is better to say soon that Voyage is down. A rate
# limit is still waited for, because it is sure to pass within a minute.
QUESTION_OUTAGE_ATTEMPTS = 3

BUSY_NOTICE = "Voyage only allows a few searches a minute. Waiting for its next free moment…"
OUTAGE_NOTICE = "Voyage isn't responding. Trying again…"

InputType = Literal["document", "query"]


class EmbeddingError(Exception):
    """Embedding failed. The message is safe to show and never includes the API key."""


@dataclass(frozen=True)
class Embeddings:
    vectors: list[list[float]]
    tokens: int  # as counted by the provider, which is what it bills


class Embedder(Protocol):
    model: str

    async def embed(self, texts: Sequence[str], input_type: InputType) -> Embeddings: ...


class VoyageEmbedder:
    """Calls Voyage's embedding API, in batches, retrying the errors that pass with time.

    Use it with `async with`, so its connections are closed afterwards.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        batch_tokens: int,
        budget: Budget,
        *,
        url: str = API_URL,
        patient: bool = True,
        on_wait: Callable[[str], None] | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """`patient` is for work that nobody is watching. `on_wait` is told, in words for the
        user, why it is taking longer."""
        self.model = model
        self._attempts = PATIENT_ATTEMPTS if patient else MAX_ATTEMPTS
        self._outage_attempts = PATIENT_ATTEMPTS if patient else QUESTION_OUTAGE_ATTEMPTS
        self._on_wait = on_wait
        self._batch_tokens = batch_tokens
        self._budget = budget
        self._url = f"{url}/embeddings"
        self._sleep = sleep
        self._client = httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=TIMEOUT if patient else QUESTION_TIMEOUT,
            transport=transport,
        )

    @classmethod
    def from_settings(
        cls,
        *,
        user_id: UUID | None = None,
        patient: bool = True,
        on_wait: Callable[[str], None] | None = None,
    ) -> Self:
        """`user_id` is who it is for, whose share of the spending limit it counts towards."""
        settings = get_settings()
        if settings.voyage_api_key is None:
            raise EmbeddingError("VOYAGE_API_KEY is not set. Add it to .env.")
        return cls(
            settings.voyage_api_key.get_secret_value(),
            settings.embedding_model,
            settings.embedding_batch_tokens,
            DailyBudget.from_settings(user_id),
            url=settings.voyage_url,
            patient=patient,
            on_wait=on_wait,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self._client.aclose()

    async def embed(self, texts: Sequence[str], input_type: InputType) -> Embeddings:
        """Embeds texts in order. `input_type` tells the model whether each text is a passage
        to be found or a question to search with, which improves matching."""
        # All of it must fit in the budget, or a long document would be paid for in part,
        # fail, and start again from nothing.
        if texts:
            await self._budget.check(self.model, sum(estimate_tokens(t) for t in texts))
        vectors: list[list[float]] = []
        tokens = 0
        for batch in self._batches(texts):
            result = await self._request(batch, input_type)
            vectors.extend(result.vectors)
            tokens += result.tokens
        return Embeddings(vectors, tokens)

    def _batches(self, texts: Sequence[str]) -> Iterator[list[str]]:
        batch: list[str] = []
        batch_tokens = 0
        for text in texts:
            if not text.strip():
                raise EmbeddingError("Cannot embed empty text.")
            size = estimate_tokens(text)
            full = len(batch) == MAX_TEXTS_PER_REQUEST or batch_tokens + size > self._batch_tokens
            if batch and full:
                yield batch
                batch, batch_tokens = [], 0
            batch.append(text)
            batch_tokens += size
        if batch:
            yield batch

    async def _request(self, texts: list[str], input_type: InputType) -> Embeddings:
        body = {
            "input": texts,
            "model": self.model,
            "input_type": input_type,
            "output_dimension": EMBEDDING_DIMENSIONS,
            # Fail rather than quietly embed only the start of a text that is too long.
            "truncation": False,
        }
        estimate = sum(estimate_tokens(t) for t in texts)
        outages = 0
        for attempt in range(1, self._attempts + 1):
            busy = False
            try:
                async with self._budget.spend(self.model, estimate) as charge:
                    response = await self._client.post(self._url, json=body)
                    if response.status_code == 200:
                        result = self._parse(response, len(texts))
                        charge.tokens = result.tokens
                        return result
                    charge.tokens = 0  # only answers are charged for
            except httpx2.TransportError as error:
                problem = no_reply(error)
            else:
                problem = _describe(response)
                busy = response.status_code == RATE_LIMITED
                if not busy and response.status_code not in OUTAGES:
                    raise EmbeddingError(problem)
            outages += not busy
            if attempt == self._attempts or outages == self._outage_attempts:
                raise EmbeddingError(problem)
            if self._on_wait:
                self._on_wait(BUSY_NOTICE if busy else OUTAGE_NOTICE)
            await self._sleep(_wait_seconds(attempt))
        raise AssertionError("unreachable")

    @staticmethod
    def _parse(response: httpx2.Response, expected: int) -> Embeddings:
        try:
            payload = response.json()
            items = sorted(payload["data"], key=lambda item: item["index"])
            vectors = [[float(x) for x in item["embedding"]] for item in items]
            tokens = int(payload["usage"]["total_tokens"])
        except (ValueError, KeyError, TypeError) as error:
            raise EmbeddingError(f"Voyage sent an unexpected response ({error!r})") from None
        if len(vectors) != expected:
            raise EmbeddingError(f"Voyage returned {len(vectors)} embeddings for {expected} texts")
        if any(len(v) != EMBEDDING_DIMENSIONS for v in vectors):
            raise EmbeddingError(
                f"Voyage returned embeddings without {EMBEDDING_DIMENSIONS} numbers"
            )
        return Embeddings(vectors, tokens)


def _wait_seconds(attempt: int) -> float:
    # Random jitter stops retries from arriving in lockstep.
    base = min(2.0**attempt, MAX_WAIT_SECONDS)
    return base * random.uniform(0.75, 1.0)  # noqa: S311


def _describe(response: httpx2.Response) -> str:
    status = response.status_code
    if status in (401, 403, RATE_LIMITED) or status in OUTAGES:
        return refused(status)
    # Something is wrong with the request itself, and only Voyage knows what.
    try:
        detail = str(response.json().get("detail", ""))[:300]
    except ValueError:
        detail = ""
    return f"{refused(status)} {detail}".strip()


async def _main(texts: list[str]) -> None:
    async with VoyageEmbedder.from_settings() as embedder:
        result = await embedder.embed(texts, "query")
    for text, vector in zip(texts, result.vectors, strict=True):
        print(f"{text!r}: {len(vector)} numbers, starting {[round(x, 4) for x in vector[:3]]}")
    print(f"{result.tokens} tokens used")


if __name__ == "__main__":
    # Try it: python -m app.embeddings "How many days off do I get?"
    try:
        asyncio.run(_main(sys.argv[1:] or ["hello"]))
    except (EmbeddingError, SpendingLimitError) as error:
        raise SystemExit(str(error)) from None
