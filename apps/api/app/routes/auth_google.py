"""Logging in with Google. The browser opens these itself, so they reply with redirects."""

import logging
import secrets
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import google
from app.db.models import OAuthAccount, User
from app.db.session import SessionDep
from app.logins import cookie_name, log_in
from app.settings import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

COOKIE = "google-login"
MINUTES_AT_GOOGLE = 10


class LoginOptions(BaseModel):
    google: bool


@router.get("/options")
async def login_options() -> LoginOptions:
    return LoginOptions(google=google.is_set_up())


@router.get("/google", status_code=303, response_class=RedirectResponse)
async def go_to_google() -> RedirectResponse:
    if not google.is_set_up():
        raise HTTPException(404, "Logging in with Google isn't set up")
    attempt = google.Attempt.new()
    response = RedirectResponse(google.login_url(attempt), 303)
    response.set_cookie(
        cookie_name(COOKIE),
        attempt.pack(),
        max_age=MINUTES_AT_GOOGLE * 60,
        httponly=True,
        secure=get_settings().cookie_secure,
        samesite="lax",  # still sent when Google sends the browser back
    )
    return response


@router.get("/google/callback", status_code=303, response_class=RedirectResponse)
async def back_from_google(
    request: Request, session: SessionDep, code: str = "", state: str = "", error: str = ""
) -> RedirectResponse:
    attempt = google.Attempt.unpack(request.cookies.get(cookie_name(COOKIE), ""))
    # Without this, a link could log you in to someone else's account without you noticing.
    if attempt is None or not secrets.compare_digest(attempt.state.encode(), state.encode()):
        return _finish("/login?problem=google")
    if error or not code:  # they pressed Cancel
        return _finish("/login")
    try:
        person = await google.fetch_user(code, attempt)
        user_id = await _find_or_add(session, person)
    except (google.GoogleError, IntegrityError) as problem:
        reason = str(problem) if isinstance(problem, google.GoogleError) else "at the same time"
        logger.warning("Could not log in with Google", extra={"fields": {"error": reason}})
        return _finish("/login?problem=google")
    if user_id is None:
        return _finish("/login?problem=disabled")
    response = _finish("/")
    await log_in(session, request, response, user_id)
    return response


def _finish(path: str) -> RedirectResponse:
    response = RedirectResponse(path, 303)
    response.delete_cookie(
        cookie_name(COOKIE), httponly=True, secure=get_settings().cookie_secure, samesite="lax"
    )
    return response


async def _find_or_add(session: AsyncSession, person: google.GoogleUser) -> UUID | None:
    """Their account, made on their first visit. None if it is disabled."""
    user = await session.scalar(
        select(User)
        .join(OAuthAccount, OAuthAccount.user_id == User.id)
        .where(OAuthAccount.provider == "google", OAuthAccount.provider_account_id == person.id)
    )
    if user is None:
        user = await _same_person(session, person)
        if user is None:
            user = User(name=person.name, email=person.email, email_verified_at=func.now())
            session.add(user)
            await session.flush()
        session.add(OAuthAccount(provider="google", provider_account_id=person.id, user_id=user.id))
        await session.flush()
    return None if user.disabled_at is not None else user.id


async def _same_person(session: AsyncSession, person: google.GoogleUser) -> User | None:
    """The account they already have with a password, if both sides prove that the address is
    theirs: here by the link we emailed, and there because Google runs the mailbox. Accounts
    that only claim the address are left alone, since anyone could have made those."""
    if not person.owns_email:
        return None
    linked = select(OAuthAccount.user_id).where(OAuthAccount.provider == "google")
    found = (
        await session.scalars(
            select(User)
            .where(
                func.lower(User.email) == person.email.lower(),
                User.email_verified_at.is_not(None),
                User.id.not_in(linked),
            )
            .limit(2)
        )
    ).all()
    return found[0] if len(found) == 1 else None  # with several, it can't tell which
