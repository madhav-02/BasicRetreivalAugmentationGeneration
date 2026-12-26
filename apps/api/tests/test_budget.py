import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import httpx2
import pytest
from fastapi.testclient import TestClient
from procrastinate.jobs import Status
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app import jobs
from app.budget import Charge, DailyBudget, SpendingLimitError
from app.db.models import DocumentStatus, Spending
from app.embeddings import VoyageEmbedder
from app.retrieval.rerank import RerankError, VoyageReranker
from app.settings import get_settings
from tests.conftest import OWNER, STRANGER


class FakeBudget:
    """Records what is spent, and refuses nothing."""

    def __init__(self) -> None:
        self.charges: list[tuple[str, int, Charge]] = []

    async def check(self, model: str, tokens: int) -> None:
        pass

    @asynccontextmanager
    async def spend(self, model: str, estimate: int) -> AsyncIterator[Charge]:
        charge = Charge(estimate)
        self.charges.append((model, estimate, charge))
        yield charge


@pytest.fixture(autouse=True)
def nothing_spent(database: None) -> Iterator[None]:
    yield
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE spending"))
    engine.dispose()


def budget(limit: str, user_id: UUID | None = None) -> DailyBudget:
    return DailyBudget(get_settings().database_url, Decimal(limit), user_id)


def spent() -> list[tuple[str, int, Decimal]]:
    engine = create_engine(get_settings().database_url)
    with Session(engine) as session:
        rows = [
            (s.model, s.tokens, s.cost_usd)
            for s in session.scalars(select(Spending).order_by(Spending.model, Spending.id))
        ]
    engine.dispose()
    return rows


async def use(limited: DailyBudget, model: str, estimate: int, used: int | None = None) -> None:
    async with limited.spend(model, estimate) as charge:
        if used is not None:
            charge.tokens = used


def run(*steps: Callable[[], Awaitable[None]]) -> None:
    async def all_of_them() -> None:
        for step in steps:
            await step()

    asyncio.run(all_of_them())


def test_the_estimate_is_replaced_by_what_was_used() -> None:
    day = budget("1")
    run(
        lambda: use(day, "voyage-4", 1000, used=800),
        lambda: use(day, "voyage-4", 1000, used=1200),
        lambda: use(day, "rerank-3", 5000, used=0),
        lambda: use(day, "rerank-3", 100),  # nothing more is known, so the estimate stays
    )
    assert spent() == [
        ("rerank-3", 0, Decimal(0)),
        ("rerank-3", 100, Decimal("0.000005")),
        ("voyage-4", 800, Decimal("0.000048")),
        ("voyage-4", 1200, Decimal("0.000072")),
    ]


def test_models_share_one_limit_and_a_refused_call_is_not_made() -> None:
    day = budget("0.10")
    run(lambda: use(day, "voyage-4", 1_000_000))  # $0.06
    called = False

    async def too_much() -> None:
        nonlocal called
        async with day.spend("rerank-3", 1_000_000):  # $0.05 more
            called = True

    with pytest.raises(SpendingLimitError, match=r"\$0\.10 a day.*midnight UTC"):
        run(too_much)
    assert not called
    run(lambda: use(day, "rerank-3", 800_000))  # exactly what is left
    assert sum(cost for _, _, cost in spent()) == Decimal("0.10")


@pytest.mark.usefixtures("stranger")
def test_one_person_cannot_use_up_what_everyone_shares() -> None:
    mine, theirs = budget("0.12", OWNER), budget("0.12", STRANGER)
    run(lambda: use(mine, "voyage-4", 1_000_000))  # $0.06, which is half
    with pytest.raises(SpendingLimitError, match="what one person can use"):
        run(lambda: use(mine, "voyage-4", 1))
    run(lambda: use(theirs, "voyage-4", 1_000_000))
    with pytest.raises(SpendingLimitError, match="spending limit"):
        run(lambda: use(theirs, "voyage-4", 1))


def test_yesterday_does_not_count() -> None:
    day = budget("0.06")
    run(lambda: use(day, "voyage-4", 1_000_000))
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        connection.execute(text("UPDATE spending SET day = day - 1"))
    engine.dispose()
    run(lambda: use(day, "voyage-4", 1_000_000))
    assert len(spent()) == 2


def test_calls_at_the_same_time_cannot_share_the_last_of_the_budget() -> None:
    async def race() -> list[BaseException | None]:
        day = budget("0.18")  # enough for three
        calls = (use(day, "voyage-4", 1_000_000) for _ in range(8))
        return await asyncio.gather(*calls, return_exceptions=True)

    results = asyncio.run(race())
    assert results.count(None) == 3
    assert sum(isinstance(r, SpendingLimitError) for r in results) == 5


def test_a_model_without_a_known_price_is_refused() -> None:
    with pytest.raises(SpendingLimitError, match="price of new-model isn't known"):
        run(lambda: use(budget("1"), "new-model", 1))


def no_requests(request: httpx2.Request) -> httpx2.Response:
    pytest.fail("called Voyage")


def test_a_long_document_is_refused_before_any_of_it_is_paid_for() -> None:
    async def embed() -> None:
        transport = httpx2.MockTransport(no_requests)
        async with VoyageEmbedder(
            "key", "voyage-4", 100, budget("0.00001"), transport=transport
        ) as embedder:
            await embedder.embed(["word " * 60] * 20, "document")  # each fits, all don't

    with pytest.raises(SpendingLimitError):
        run(embed)
    assert spent() == []


def test_failed_calls_are_free_and_uncertain_ones_are_counted() -> None:
    replies: list[httpx2.Response | Exception] = [
        httpx2.Response(429),
        httpx2.ReadTimeout("slow"),
        httpx2.Response(400),
    ]

    def handle(request: httpx2.Request) -> httpx2.Response:
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    fake = FakeBudget()

    async def no_wait(seconds: float) -> None:
        pass

    async def embed() -> None:
        transport = httpx2.MockTransport(handle)
        async with VoyageEmbedder(
            "key", "voyage-4", 100, fake, transport=transport, sleep=no_wait
        ) as embedder:
            await embedder.embed(["four"], "query")

    with pytest.raises(Exception, match="HTTP 400"):
        run(embed)
    estimate = fake.charges[0][1]
    assert estimate > 0
    assert [charge.tokens for _, _, charge in fake.charges] == [0, estimate, 0]


@pytest.mark.parametrize(("patient", "error"), [(False, RerankError), (True, SpendingLimitError)])
def test_reranking_is_refused_too(patient: bool, error: type[Exception]) -> None:
    from tests.test_hybrid import hits

    async def rerank() -> None:
        transport = httpx2.MockTransport(no_requests)
        async with VoyageReranker(
            "key", "rerank-3", budget("0"), patient=patient, transport=transport
        ) as reranker:
            await reranker.rerank("How much?", hits("ab"))

    with pytest.raises(error, match="spending limit"):
        run(rerank)


@pytest.fixture
def no_money(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real embedder with a limit of zero, and no way to reach Voyage."""

    def make() -> VoyageEmbedder:
        transport = httpx2.MockTransport(no_requests)
        return VoyageEmbedder("key", "voyage-4", 6000, budget("0"), transport=transport)

    from app.routes import ask

    monkeypatch.setattr(ask, "make_embedder", lambda user_id, on_wait: make())
    monkeypatch.setattr(jobs, "make_embedder", lambda user_id: make())


@pytest.mark.usefixtures("no_money")
def test_a_question_over_the_limit_says_so(client: TestClient) -> None:
    from tests.test_ask import post

    _, _, events = post(client, "How much leave?")
    [(name, data)] = events
    assert name == "error"
    assert "spending limit of $0.00 a day" in data["message"]


@pytest.mark.usefixtures("no_money")
def test_a_document_over_the_limit_fails_at_once_with_the_reason(uploads_dir: Path) -> None:
    from tests.test_ingest_job import run_ingest_job
    from tests.test_pipeline import add_document, load

    document_id = add_document(uploads_dir)
    assert asyncio.run(run_ingest_job(document_id)) == Status.FAILED
    document, _ = load(document_id)
    assert document.status == DocumentStatus.FAILED
    assert "spending limit" in (document.error or "")
