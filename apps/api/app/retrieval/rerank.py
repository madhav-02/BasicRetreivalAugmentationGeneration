"""Puts passages in a better order by reading each one together with the question.

Search compares embeddings made separately, before the question was known. A reranker reads
the question and a passage side by side, which is more accurate but too slow for a whole
library, so it only sorts the passages that search has already picked.
"""

from collections.abc import Sequence
from dataclasses import replace
from types import TracebackType
from typing import Protocol, Self

import httpx2

from app.retrieval.search import Hit
from app.settings import get_settings

VOYAGE_URL = "https://api.voyageai.com/v1/rerank"

# There are no retries. Someone is waiting, and the order from search is good enough to use.
TIMEOUT = httpx2.Timeout(5, connect=3)


class RerankError(Exception):
    """Reranking failed. The message is safe to log and never includes the API key."""


class Reranker(Protocol):
    async def rerank(self, question: str, hits: Sequence[Hit]) -> list[Hit]: ...


class VoyageReranker:
    """Calls Voyage's reranking API. Use it with `async with`, so its connections are closed."""

    def __init__(
        self, api_key: str, model: str, *, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        self.model = model
        self._client = httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {api_key}"}, timeout=TIMEOUT, transport=transport
        )

    @classmethod
    def from_settings(cls) -> Self:
        settings = get_settings()
        if settings.voyage_api_key is None:
            raise RerankError("VOYAGE_API_KEY is not set. Add it to .env.")
        return cls(settings.voyage_api_key.get_secret_value(), settings.rerank_model)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self._client.aclose()

    async def rerank(self, question: str, hits: Sequence[Hit]) -> list[Hit]:
        """All of `hits`, best first. Each `score` becomes the reranker's, from 0 to 1."""
        if not hits:
            return []
        body = {
            "query": question,
            "documents": [_text_to_rank(hit) for hit in hits],
            "model": self.model,
        }
        try:
            response = await self._client.post(VOYAGE_URL, json=body)
        except httpx2.TransportError as error:
            raise RerankError(f"Could not reach Voyage: {type(error).__name__}") from None
        if response.status_code != 200:
            # Not the reply's text, which could repeat what was in the documents.
            raise RerankError(f"Voyage refused to rerank (HTTP {response.status_code})")
        try:
            scores = {
                int(item["index"]): float(item["relevance_score"])
                for item in response.json()["data"]
            }
        except (ValueError, KeyError, TypeError) as error:
            raise RerankError(f"Voyage sent an unexpected response ({error!r})") from None
        if scores.keys() != set(range(len(hits))):
            raise RerankError(f"Voyage scored {len(scores)} passages instead of {len(hits)}")
        ranked = [replace(hit, score=scores[n]) for n, hit in enumerate(hits)]
        return sorted(ranked, key=lambda hit: hit.score, reverse=True)


def _text_to_rank(hit: Hit) -> str:
    """The passage with its section titles, which often say what it is about."""
    return "\n".join([" > ".join(hit.headings), hit.text]) if hit.headings else hit.text
