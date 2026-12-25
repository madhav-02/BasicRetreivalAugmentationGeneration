"""Links sent by email that work once, to confirm an address or choose a new password."""

import hashlib
import logging
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app import emails
from app.db.models import AuthToken, User

logger = logging.getLogger(__name__)

Purpose = Literal["verify_email", "reset_password"]

VALID_FOR: dict[Purpose, timedelta] = {
    "verify_email": timedelta(hours=24),
    "reset_password": timedelta(minutes=30),
}
# So nobody can flood someone's inbox, or use up what the email service allows in a day.
MOST_PER_HOUR = 3


@dataclass(frozen=True)
class Link:
    id: UUID
    user_id: UUID


def _hash(code: str) -> bytes:
    return hashlib.sha256(code.encode()).digest()


async def send_link(engine: AsyncEngine, user_id: UUID, purpose: Purpose) -> None:
    """Emails a new link, unless there is no reason to. Only the newest one works."""
    async with AsyncSession(engine) as session:
        # Locked, so that two at once can't both be under the limit.
        user = await session.get(User, user_id, with_for_update=True)
        if user is None or user.disabled_at is not None:
            return
        confirmed = user.email_verified_at is not None
        # An unconfirmed address may be a stranger's, who could then take over the account.
        if confirmed != (purpose == "reset_password"):
            return
        mine = (AuthToken.user_id == user_id, AuthToken.purpose == purpose)
        recent = await session.scalar(
            select(func.count()).where(
                *mine, AuthToken.created_at > func.now() - timedelta(hours=1)
            )
        )
        if recent is not None and recent >= MOST_PER_HOUR:
            logger.warning("Too many emails for user %s, not sending another", user_id)
            return

        code = secrets.token_urlsafe(32)
        await session.execute(
            update(AuthToken).where(*mine, AuthToken.used_at.is_(None)).values(used_at=func.now())
        )
        session.add(
            AuthToken(
                user_id=user_id,
                purpose=purpose,
                token_hash=_hash(code),
                expires_at=func.now() + VALID_FOR[purpose],
            )
        )
        await session.flush()
        write = emails.confirmation if purpose == "verify_email" else emails.password_reset
        await emails.send(user.email, *write(user.username or user.name, code))
        # Only now, so an email that couldn't be sent doesn't count, and earlier links still work.
        await session.commit()
        logger.info("Sent an email to user %s", user_id, extra={"fields": {"purpose": purpose}})


async def find_link(session: AsyncSession, code: str, purpose: Purpose) -> Link | None:
    """The link with this code, if it still works."""
    found = (
        await session.execute(
            select(AuthToken.id, AuthToken.user_id)
            .join(User, User.id == AuthToken.user_id)
            .where(
                AuthToken.token_hash == _hash(code),
                AuthToken.purpose == purpose,
                AuthToken.used_at.is_(None),
                AuthToken.expires_at > func.now(),
                User.disabled_at.is_(None),
            )
        )
    ).one_or_none()
    return Link(*found) if found else None


async def use_up(session: AsyncSession, link: Link) -> bool:
    """False if it was used in the meantime."""
    used = await session.scalar(
        update(AuthToken)
        .where(AuthToken.id == link.id, AuthToken.used_at.is_(None))
        .values(used_at=func.now())
        .returning(AuthToken.id)
    )
    return used is not None
