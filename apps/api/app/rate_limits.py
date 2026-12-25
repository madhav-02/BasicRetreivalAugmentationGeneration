"""Slows down guessing passwords and making accounts in bulk.

Attempts are counted in the database, so restarting the app doesn't forget them. They are
counted before the password is checked, so many at once can't slip through together.
"""

import hashlib
import ipaddress
import logging
import math
from dataclasses import dataclass
from datetime import timedelta

from fastapi import HTTPException, Request
from sqlalchemy import case, delete, extract, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import RateLimit

logger = logging.getLogger(__name__)

# Set by the web app (see apps/web/lib/api.ts), the only one that can reach this API.
ADDRESS_HEADER = "x-client-address"


@dataclass(frozen=True)
class Limit:
    name: str
    most: int
    within: timedelta


# Strict, because it only affects whoever is guessing from this address.
LOGIN = Limit("login", 5, timedelta(minutes=15))
# Guessing one account from many addresses. Looser, or anyone could keep its owner out.
LOGIN_ACCOUNT = Limit("login-account", 50, timedelta(hours=1))
# Guessing many accounts from one address. Looser, as an office can share an address.
LOGIN_ADDRESS = Limit("login-address", 50, timedelta(minutes=15))
SIGN_UP = Limit("sign-up", 20, timedelta(hours=1))
FORGOTTEN = Limit("forgotten", 20, timedelta(hours=1))


def client_address(request: Request) -> str | None:
    """Where the request came from, or None if that isn't known."""
    try:
        return str(ipaddress.ip_address(request.headers.get(ADDRESS_HEADER, "")))
    except ValueError:
        return None


def _key(limit: Limit, who: tuple[str | None, ...]) -> bytes:
    # Hashed, because people sometimes type their password where the username belongs.
    return hashlib.sha256("\0".join([limit.name, *(w or "" for w in who)]).encode()).digest()


async def count_attempt(session: AsyncSession, limit: Limit, *who: str | None) -> None:
    """Refuses the request if there were too many. Commits, so that it counts either way."""
    over = RateLimit.ends_at <= func.now()
    new = insert(RateLimit).values(key=_key(limit, who), count=1, ends_at=func.now() + limit.within)
    count, wait = (
        await session.execute(
            new.on_conflict_do_update(
                index_elements=[RateLimit.key],
                set_={
                    "count": case((over, 1), else_=RateLimit.count + 1),
                    "ends_at": case((over, new.excluded.ends_at), else_=RateLimit.ends_at),
                },
            ).returning(RateLimit.count, extract("epoch", RateLimit.ends_at - func.now()))
        )
    ).one()
    await session.commit()
    if count > limit.most:
        if count == limit.most + 1:
            logger.warning("Too many attempts", extra={"fields": {"limit": limit.name}})
        seconds = max(1, math.ceil(wait))
        minutes = math.ceil(seconds / 60)
        raise HTTPException(
            429,
            f"Too many attempts. Try again in {minutes} {'minute' if minutes == 1 else 'minutes'}.",
            headers={"Retry-After": str(seconds)},
        )


async def forget_attempts(session: AsyncSession, limit: Limit, *who: str | None) -> None:
    await session.execute(delete(RateLimit).where(RateLimit.key == _key(limit, who)))
