"""Keeps a day's spending on paid services under a limit.

Every paid call is counted before it is made, at an estimated price, and refused if it
would go over. Afterwards the estimate is replaced by what was really used. The count is in
the database, so the API, the worker and scoring runs share one limit. One person can only
use part of it, so that something is left for the others.

Prices are list prices, so a free allowance isn't taken into account: calls may be refused
before anything has been paid, but never the other way round.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol, Self
from uuid import UUID

from sqlalchemy import URL, ColumnElement, Date, cast, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from app.db.models import Spending
from app.settings import get_settings

logger = logging.getLogger(__name__)

# Dollars per million tokens, from docs.voyageai.com/docs/pricing in December 2026. The
# first 200 million are free. Models that run on this computer cost nothing.
PRICES = {
    "voyage-4-large": Decimal("0.12"),
    "voyage-4": Decimal("0.06"),
    "voyage-4-lite": Decimal("0.02"),
    "rerank-3": Decimal("0.05"),
}

# How much of the limit one person can use.
PERSONAL_SHARE = Decimal("0.5")

# Any number, as long as nothing else in this database locks the same one.
LOCK = 5_040_504


class SpendingLimitError(Exception):
    """A paid call was refused. The message is written for the user."""


@dataclass
class Charge:
    """What a call used. Starts as the estimate, which stays if nothing better is known:
    after losing the connection, for example, it may still have been charged."""

    tokens: int


class Budget(Protocol):
    async def check(self, model: str, tokens: int) -> None:
        """Raises SpendingLimitError if that many tokens don't fit in today's limit."""

    def spend(self, model: str, estimate: int) -> AbstractAsyncContextManager[Charge]:
        """Wrap around one paid call. Set `tokens` on the result to what was really used."""


class DailyBudget:
    def __init__(self, database_url: URL, limit: Decimal, user_id: UUID | None = None) -> None:
        """`user_id` is who the calls are for, or None for tools run by hand."""
        self._limit = limit
        self._user_id = user_id
        # Has connections of its own, so spending counts even if the work around it is undone.
        self._engine = create_async_engine(database_url, poolclass=NullPool)

    @classmethod
    def from_settings(cls, user_id: UUID | None = None) -> Self:
        settings = get_settings()
        return cls(settings.database_url, settings.daily_spend_limit_usd, user_id)

    async def check(self, model: str, tokens: int) -> None:
        async with self._engine.connect() as connection:
            await self._refuse_if_over(connection, _cost(model, tokens))

    @asynccontextmanager
    async def spend(self, model: str, estimate: int) -> AsyncIterator[Charge]:
        spending_id = await self._reserve(model, estimate)
        charge = Charge(estimate)
        try:
            yield charge
        finally:
            if charge.tokens != estimate:
                await self._correct(spending_id, model, charge.tokens)

    async def _reserve(self, model: str, tokens: int) -> UUID:
        cost = _cost(model, tokens)
        async with self._engine.begin() as connection:
            # One at a time, or two calls could both take the last of the budget.
            await connection.execute(select(func.pg_advisory_xact_lock(LOCK)))
            await self._refuse_if_over(connection, cost)
            result = await connection.execute(
                insert(Spending)
                .values(
                    day=_today(),
                    user_id=self._user_id,
                    model=model,
                    tokens=tokens,
                    cost_usd=cost,
                )
                .returning(Spending.id)
            )
            return result.scalar_one()

    async def _correct(self, spending_id: UUID, model: str, tokens: int) -> None:
        async with self._engine.begin() as connection:
            await connection.execute(
                update(Spending)
                .where(Spending.id == spending_id)
                .values(tokens=tokens, cost_usd=_cost(model, tokens))
            )

    async def _refuse_if_over(self, connection: AsyncConnection, cost: Decimal) -> None:
        today = select(func.coalesce(func.sum(Spending.cost_usd), 0)).where(
            Spending.day == _today()
        )
        spent = (await connection.execute(today)).scalar_one()
        if spent + cost > self._limit:
            self._log_refusal(spent, cost, self._limit)
            raise SpendingLimitError(
                f"This would go over your spending limit of ${self._limit:.2f} a day. "
                "Try again after midnight UTC, or raise DAILY_SPEND_LIMIT_USD in .env."
            )
        if self._user_id is None:
            return
        mine = today.where(Spending.user_id == self._user_id)
        spent, share = (await connection.execute(mine)).scalar_one(), self._limit * PERSONAL_SHARE
        if spent + cost > share:
            self._log_refusal(spent, cost, share)
            raise SpendingLimitError(
                "This would go over what one person can use in a day. Try again after midnight UTC."
            )

    def _log_refusal(self, spent: Decimal, cost: Decimal, limit: Decimal) -> None:
        logger.warning(
            "Refused a paid call",
            extra={"fields": {"user": self._user_id, "spent": spent, "cost": cost, "limit": limit}},
        )


def _today() -> ColumnElement[date]:
    return cast(func.timezone("UTC", func.now()), Date)


def _cost(model: str, tokens: int) -> Decimal:
    price = PRICES.get(model)
    if price is None:
        raise SpendingLimitError(
            f"The price of {model} isn't known, so its cost can't be limited. "
            "Add it to PRICES in app/budget.py."
        )
    return tokens * price / 1_000_000
