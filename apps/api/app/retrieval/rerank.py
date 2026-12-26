"""Puts passages in a better order by reading each one together with the question.

Search compares embeddings made separately, before the question was known. A reranker reads
the question and a passage side by side, which is more accurate but too slow for a whole
library, so it only sorts the passages that search has already picked.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from types import TracebackType
from typing import Protocol, Self
from uuid import UUID

import httpx2

from app.budget import Budget, DailyBudget, SpendingLimitError
from app.ingestion.chunking import estimate_tokens
from app.retrieval.search import Hit
from app.settings import get_settings
from app.voyage import API_URL, RATE_LIMITED, no_reply, refused

TIMEOUT = httpx2.Timeout(5, connect=3)

# Without a payment method, Voyage only allows about one question a minute. Scoring runs
# wait for their turn, or the scores would depend on how fast they happened to go.
PATIENT_ATTEMPTS = 10
PATIENT_WAIT_SECONDS = 20


class RerankError(Exception):
    """Reranking failed. The message is safe to log and never includes the API key."""


@dataclass(frozen=True)
class Ranking:
    hits: list[Hit]  # best first, with the reranker's scores
    tokens: int  # as counted by the provider, which is what it bills


class Reranker(Protocol):
    model: str

    async def rerank(self, question: str, hits: Sequence[Hit]) -> Ranking: ...


class VoyageReranker:
    """Calls Voyage's reranking API. Use it with `async with`, so its connections are closed.

    Normally it doesn't try again: someone is waiting, and the order from search is good
    enough to use. A `patient` one waits when Voyage says it is asked too often.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        budget: Budget,
        *,
        url: str = API_URL,
        patient: bool = False,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.model = model
        self._budget = budget
        self._url = f"{url}/rerank"
        self._patient = patient
        self._attempts = PATIENT_ATTEMPTS if patient else 1
        self._sleep = sleep
        self._client = httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {api_key}"}, timeout=TIMEOUT, transport=transport
        )

    @classmethod
    def from_settings(cls, *, user_id: UUID | None = None, patient: bool = False) -> Self:
        """`user_id` is who it is for, whose share of the spending limit it counts towards."""
        settings = get_settings()
        if settings.voyage_api_key is None:
            raise RerankError("VOYAGE_API_KEY is not set. Add it to .env.")
        return cls(
            settings.voyage_api_key.get_secret_value(),
            settings.rerank_model,
            DailyBudget.from_settings(user_id),
            url=settings.voyage_url,
            patient=patient,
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

    async def rerank(self, question: str, hits: Sequence[Hit]) -> Ranking:
        """All of `hits`, best first. Each `score` becomes the reranker's, from 0 to 1."""
        if not hits:
            return Ranking([], 0)
        documents = [_text_to_rank(hit) for hit in hits]
        # The question is read again with every passage, and charged for each time.
        estimate = sum(estimate_tokens(d) for d in documents)
        estimate += estimate_tokens(question) * len(documents)
        body = {
            "query": question,
            "documents": documents,
            "model": self.model,
        }
        for attempt in range(1, self._attempts + 1):
            try:
                async with self._budget.spend(self.model, estimate) as charge:
                    response = await self._client.post(self._url, json=body)
                    if response.status_code == 200:
                        ranking = self._parse(response, hits)
                        charge.tokens = ranking.tokens
                        return ranking
                    charge.tokens = 0  # only answers are charged for
            except SpendingLimitError as error:
                if self._patient:
                    raise  # scores without reranking would be wrong, so stop instead
                raise RerankError(str(error)) from None
            except httpx2.TransportError as error:
                raise RerankError(no_reply(error)) from None
            if response.status_code != RATE_LIMITED or attempt == self._attempts:
                break
            await self._sleep(PATIENT_WAIT_SECONDS)
        # Not the reply's text, which could repeat what was in the documents.
        raise RerankError(refused(response.status_code))

    @staticmethod
    def _parse(response: httpx2.Response, hits: Sequence[Hit]) -> Ranking:
        try:
            payload = response.json()
            scores = {
                int(item["index"]): float(item["relevance_score"]) for item in payload["data"]
            }
            tokens = int(payload["usage"]["total_tokens"])
        except (ValueError, KeyError, TypeError) as error:
            raise RerankError(f"Voyage sent an unexpected response ({error!r})") from None
        if scores.keys() != set(range(len(hits))):
            raise RerankError(f"Voyage scored {len(scores)} passages instead of {len(hits)}")
        ranked = [replace(hit, score=scores[n]) for n, hit in enumerate(hits)]
        return Ranking(sorted(ranked, key=lambda hit: hit.score, reverse=True), tokens)


def _text_to_rank(hit: Hit) -> str:
    """The passage with its section titles, which often say what it is about."""
    return "\n".join([" > ".join(hit.headings), hit.text]) if hit.headings else hit.text
