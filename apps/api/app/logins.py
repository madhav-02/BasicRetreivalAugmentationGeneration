"""Keeps people logged in. The browser holds a random code in a cookie, and the database only
the code's hash, so a copy of the database can't be used to log in."""

import hashlib
import secrets
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LoginSession, User
from app.rate_limits import client_address
from app.settings import get_settings
from app.text import storable

LASTS = timedelta(days=30)
LASTS_UNUSED = timedelta(days=7)
# Noting every request would mean a write for each one.
NOTE_USE_EVERY = timedelta(hours=1)
MAX_USER_AGENT_LENGTH = 300

NOT_LOGGED_IN = HTTPException(401, "Log in to continue")
NOT_CONFIRMED = HTTPException(403, "Confirm your email to continue")


def cookie_name(kind: str = "session") -> str:
    # Browsers accept a __Host- cookie only over HTTPS and only from this exact site, so
    # nothing else on the same domain can replace it.
    return f"__Host-{kind}" if get_settings().cookie_secure else kind


def _hash(code: str) -> bytes:
    # Fast is fine here: unlike a password, 256 random bits can't be guessed.
    return hashlib.sha256(code.encode()).digest()


async def log_in(
    session: AsyncSession, request: Request, response: Response, user_id: UUID
) -> None:
    """Always with a new code, so one planted in the browser beforehand is worth nothing."""
    await _forget(session, request)
    code = secrets.token_urlsafe(32)
    session.add(
        LoginSession(
            user_id=user_id,
            token_hash=_hash(code),
            ip_address=client_address(request),
            user_agent=storable(request.headers.get("user-agent", ""))[:MAX_USER_AGENT_LENGTH],
            expires_at=func.now() + LASTS,
        )
    )
    await session.commit()
    response.set_cookie(
        cookie_name(),
        code,
        max_age=int(LASTS.total_seconds()),
        httponly=True,  # scripts on the page can't read it
        secure=get_settings().cookie_secure,
        samesite="lax",  # not sent along when another website posts to this one
    )


async def log_out(session: AsyncSession, request: Request, response: Response) -> None:
    await _forget(session, request)
    await session.commit()
    response.delete_cookie(
        cookie_name(), httponly=True, secure=get_settings().cookie_secure, samesite="lax"
    )


async def _forget(session: AsyncSession, request: Request) -> None:
    code = request.cookies.get(cookie_name())
    if code:
        await session.execute(delete(LoginSession).where(LoginSession.token_hash == _hash(code)))


async def current_user(request: Request) -> User:
    """Whoever sent this request. Refuses it if they aren't logged in."""
    code = request.cookies.get(cookie_name())
    if not code:
        raise NOT_LOGGED_IN
    # Its own short connection: a request's shared one stays open while an answer is written.
    async with AsyncSession(request.app.state.engine, expire_on_commit=False) as session:
        found = (
            await session.execute(
                select(
                    User,
                    LoginSession.id,
                    (LoginSession.last_used_at < func.now() - NOTE_USE_EVERY),
                )
                .join(LoginSession, LoginSession.user_id == User.id)
                .where(
                    LoginSession.token_hash == _hash(code),
                    LoginSession.expires_at > func.now(),
                    LoginSession.last_used_at > func.now() - LASTS_UNUSED,
                    User.disabled_at.is_(None),
                )
            )
        ).one_or_none()
        if found is None:
            raise NOT_LOGGED_IN
        user, login_id, note_use = found
        if note_use:
            await session.execute(
                update(LoginSession)
                .where(LoginSession.id == login_id)
                .values(last_used_at=func.now())
            )
            await session.commit()
        return user


CurrentUser = Annotated[User, Depends(current_user)]


async def confirmed_user(user: CurrentUser) -> User:
    """The same, once they have shown that their email address is theirs."""
    if user.email_verified_at is None:
        raise NOT_CONFIRMED
    return user


ConfirmedUser = Annotated[User, Depends(confirmed_user)]
