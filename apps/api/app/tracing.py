"""Records how an answer was made, so a wrong one can be explained later.

A Trace is filled in along the way: which passages each search found and where they ended
up, how long each step took, how many tokens it used, and with which models. Questions that
failed or were stopped are recorded too, as far as they got.

It holds no text from the documents, only which passages they were. So deleting a document
leaves nothing of its contents behind here.
"""

import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Message, QueryTrace
from app.retrieval.search import Hit

# Dollars per million tokens, without the free allowance. Local models cost nothing.
PRICES = {"voyage-4": Decimal("0.06"), "rerank-3": Decimal("0.05")}

Stage = Literal["meaning", "keywords", "merged", "reranked"]
Step = Literal["rewrite", "embed", "search", "rerank", "answer"]
Outcome = Literal["answered", "failed", "stopped"]


@dataclass
class Trace:
    # The question as it was searched for, which differs from what was typed for a follow-up.
    question: str | None = None
    # The documents the search was kept to, or None for all of them.
    document_ids: list[UUID] | None = None
    # Every passage a search found, with its place and score at each stage it reached.
    candidates: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    timings_ms: dict[str, int] = field(default_factory=dict)
    tokens: dict[str, int] = field(default_factory=dict)
    # The models, prompt and search settings that were used.
    versions: dict[str, Any] = field(default_factory=dict)
    # Citation numbers the model made up, which were taken out of the answer.
    removed_citations: list[int] = field(default_factory=list)
    # Why the passages kept their merged order, if reranking failed.
    rerank_error: str | None = None
    # Until something else is known: a stopped answer has no chance to say so itself.
    outcome: Outcome = "stopped"
    error: str | None = None
    _started: float = field(default_factory=time.perf_counter)

    @contextmanager
    def timed(self, step: Step) -> Iterator[None]:
        """Also counts a step that fails, which may be the slowest one."""
        started = time.perf_counter()
        try:
            yield
        finally:
            self.timings_ms[step] = _milliseconds_since(started)

    def first_text(self) -> None:
        """Call for every piece of the answer. Only the first one counts."""
        self.timings_ms.setdefault("first_text", _milliseconds_since(self._started))

    def ranked(self, stage: Stage, hits: Sequence[Hit]) -> None:
        for place, hit in enumerate(hits, 1):
            self._candidate(hit)[stage] = {"place": place, "score": hit.score}

    def given(self, passages: Sequence[Hit]) -> None:
        """The passages the model answers from, numbered as it sees them."""
        for number, hit in enumerate(passages, 1):
            self._candidate(hit)["passage"] = number

    def cited(self, number: int, passage: Hit) -> None:
        self._candidate(passage)["citation"] = number

    def _candidate(self, hit: Hit) -> dict[str, Any]:
        return self.candidates.setdefault(
            hit.chunk_id,
            {
                "chunk_id": str(hit.chunk_id),
                "document_id": str(hit.document_id),
                "filename": hit.filename,
                "page_start": hit.page_start,
                "page_end": hit.page_end,
            },
        )

    @property
    def cost_usd(self) -> Decimal | None:
        """At list price. Empty if a paid model was used whose price isn't known."""
        total = Decimal(0)
        for step, model in (("embed", "embedding_model"), ("rerank", "rerank_model")):
            if tokens := self.tokens.get(step):
                price = PRICES.get(self.versions.get(model, ""))
                if price is None:
                    return None
                total += tokens * price / 1_000_000
        return total

    async def save(self, session: AsyncSession, message_id: UUID) -> None:
        """Does nothing if the conversation has been deleted. The lock keeps it from being
        deleted between the check and the insert."""
        message = await session.scalar(
            select(Message.id)
            .where(Message.id == message_id)
            .with_for_update(read=True, key_share=True)
        )
        if message is None:
            return
        await session.execute(
            insert(QueryTrace).values(
                message_id=message_id,
                outcome=self.outcome,
                error=self.error,
                question=self.question,
                document_ids=self.document_ids,
                candidates=list(self.candidates.values()),
                removed_citations=self.removed_citations,
                rerank_error=self.rerank_error,
                timings_ms={**self.timings_ms, "total": _milliseconds_since(self._started)},
                tokens=self.tokens,
                cost_usd=self.cost_usd,
                versions=self.versions,
            )
        )


def _milliseconds_since(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)
