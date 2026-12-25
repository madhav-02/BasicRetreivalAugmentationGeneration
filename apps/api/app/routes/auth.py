"""Signing up, logging in and logging out."""

import logging
import re
from typing import Annotated, Self
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import AfterValidator, BaseModel
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert

from app.db.models import AuthToken, LoginSession, PasswordCredential, User
from app.db.session import SessionDep
from app.email_links import Purpose, find_link, use_up
from app.jobs import queue_email_link
from app.logins import CurrentUser, log_in, log_out
from app.passwords import (
    UnsuitablePasswordError,
    check_new_password,
    hash_password,
    is_outdated,
    verify_password,
)
from app.rate_limits import (
    FORGOTTEN,
    LOGIN,
    LOGIN_ACCOUNT,
    LOGIN_ADDRESS,
    SIGN_UP,
    client_address,
    count_attempt,
    forget_attempts,
)
from app.text import storable

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

# Only catches typing mistakes. Whether the address exists can't be told from how it looks.
# Without the characters that would make it several addresses in an email's header.
EMAIL = re.compile(r"[^@\s,;:<>()\"\\]+@[^@\s,;:<>()\"\\]+\.[^@\s,;:<>()\"\\.]+")
MAX_EMAIL_LENGTH = 254
USERNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{2,29}")

LINK_ENDED = HTTPException(400, "This link has expired or was already used. Ask for a new one.")

TidyText = Annotated[str, AfterValidator(lambda text: storable(text).strip())]


# Lengths are checked below rather than here, because FastAPI's own replies to invalid
# requests repeat what was sent, and that would include the password.
class Login(BaseModel):
    username: TidyText
    password: str


class SignUp(Login):
    email: TidyText


class ForgottenPassword(BaseModel):
    username: TidyText


class NewEmail(BaseModel):
    email: TidyText


class EmailCode(BaseModel):
    code: str


class NewPassword(EmailCode):
    password: str


class UserOut(BaseModel):
    id: UUID
    name: str
    email: str
    email_confirmed: bool

    @classmethod
    def of(cls, user: User) -> Self:
        return cls(
            id=user.id,
            name=user.name,
            email=user.email,
            email_confirmed=user.email_verified_at is not None,
        )


def _check_email(email: str) -> None:
    if len(email) > MAX_EMAIL_LENGTH or not EMAIL.fullmatch(email):
        raise HTTPException(422, "Enter a valid email address")


@router.post(
    "/signup",
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {"description": "This username is taken"},
        422: {"description": "The username, email or password can't be used"},
    },
)
async def sign_up(
    body: SignUp, request: Request, response: Response, session: SessionDep
) -> UserOut:
    if not USERNAME.fullmatch(body.username):
        raise HTTPException(
            422, "Use 3 to 30 letters, numbers, dots, dashes or underscores for your username"
        )
    _check_email(body.email)
    await count_attempt(session, SIGN_UP, client_address(request))
    try:
        await check_new_password(body.password)
    except UnsuitablePasswordError as error:
        raise HTTPException(422, str(error)) from None
    password_hash = await hash_password(body.password)

    # The database decides whether the username is taken, so two sign-ups at once can't both win.
    user = await session.scalar(
        insert(User)
        .values(username=body.username, name=body.username, email=body.email)
        .on_conflict_do_nothing(index_elements=[text("lower(username)")])
        .returning(User)
    )
    if user is None:
        raise HTTPException(409, "This username is taken. Choose another one.")
    session.add(PasswordCredential(user_id=user.id, password_hash=password_hash))
    await log_in(session, request, response, user.id)
    await _email(user.id, "verify_email")
    return UserOut.of(user)


async def _email(user_id: UUID | None, purpose: Purpose) -> None:
    """Nobody has to be told if this fails: they can ask for another email."""
    try:
        await queue_email_link(user_id, purpose)
    except Exception as error:
        logger.error("Could not queue an email", extra={"fields": {"error": type(error).__name__}})


@router.post(
    "/login",
    responses={
        401: {"description": "Wrong username or password"},
        429: {"description": "Too many attempts"},
    },
)
async def log_in_with_password(
    body: Login, request: Request, response: Response, session: SessionDep
) -> UserOut:
    username, address = body.username.lower(), client_address(request)
    # Also for usernames that don't exist, so this doesn't tell which ones do.
    await count_attempt(session, LOGIN_ADDRESS, address)
    await count_attempt(session, LOGIN, username, address)
    await count_attempt(session, LOGIN_ACCOUNT, username)
    found = (
        await session.execute(
            select(User, PasswordCredential)
            .join(PasswordCredential, PasswordCredential.user_id == User.id)
            .where(func.lower(User.username) == username, User.disabled_at.is_(None))
        )
    ).one_or_none()
    user, credential = found if found else (None, None)
    # Gives the database connection back while the password is checked, which is slow.
    await session.commit()

    # The same reply whatever was wrong, so it doesn't tell who has an account.
    correct = await verify_password(credential.password_hash if credential else None, body.password)
    if not correct or user is None or credential is None:
        raise HTTPException(401, "Username or password is incorrect")
    if is_outdated(credential.password_hash):
        credential.password_hash = await hash_password(body.password)
    await forget_attempts(session, LOGIN, username, address)
    await log_in(session, request, response, user.id)
    return UserOut.of(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def log_out_here(request: Request, response: Response, session: SessionDep) -> None:
    """Logs out this browser. Fine to call when not logged in."""
    await log_out(session, request, response)


@router.get("/me", responses={401: {"description": "Not logged in"}})
async def me(user: CurrentUser) -> UserOut:
    return UserOut.of(user)


@router.post("/email/send", status_code=status.HTTP_202_ACCEPTED)
async def send_confirmation(user: CurrentUser) -> None:
    """Sends another link to confirm your email address."""
    await _email(user.id, "verify_email")


@router.put(
    "/email",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        409: {"description": "Your email is already confirmed"},
        422: {"description": "Not an email address"},
    },
)
async def correct_email(body: NewEmail, user: CurrentUser, session: SessionDep) -> None:
    """For a mistyped address, which could never be confirmed. Sends a link to the new one."""
    _check_email(body.email)
    changed = await session.scalar(
        update(User)
        .where(User.id == user.id, User.email_verified_at.is_(None))
        .values(email=body.email)
        .returning(User.id)
    )
    if changed is None:
        raise HTTPException(409, "Your email is already confirmed")
    # A link sent to the old address mustn't confirm the new one.
    await session.execute(
        update(AuthToken)
        .where(AuthToken.user_id == user.id, AuthToken.used_at.is_(None))
        .values(used_at=func.now())
    )
    await session.commit()
    await _email(user.id, "verify_email")


@router.post(
    "/email/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={400: {"description": "The link doesn't work any more"}},
)
async def confirm_email(body: EmailCode, session: SessionDep) -> None:
    """Needs no login, because the link may be opened on another device."""
    link = await find_link(session, body.code, "verify_email")
    if link is None or not await use_up(session, link):
        raise LINK_ENDED
    await session.execute(
        update(User).where(User.id == link.user_id).values(email_verified_at=func.now())
    )
    await session.commit()


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(body: ForgottenPassword, request: Request, session: SessionDep) -> None:
    """Emails a link, if the account exists and its address is confirmed. The reply is always
    the same, so it doesn't tell whether it does."""
    await count_attempt(session, FORGOTTEN, client_address(request))
    user_id = await session.scalar(
        select(User.id)
        .join(PasswordCredential, PasswordCredential.user_id == User.id)
        .where(func.lower(User.username) == body.username.lower())
    )
    await _email(user_id, "reset_password")


@router.post(
    "/password/reset",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        400: {"description": "The link doesn't work any more"},
        422: {"description": "The password can't be used"},
    },
)
async def reset_password(body: NewPassword, request: Request, session: SessionDep) -> None:
    """Replaces the password and logs out everywhere, in case someone else had got in."""
    link = await find_link(session, body.code, "reset_password")
    # Gives the database connection back while the password is hashed, which is slow.
    await session.commit()
    if link is None:
        raise LINK_ENDED
    try:
        await check_new_password(body.password)
    except UnsuitablePasswordError as error:
        raise HTTPException(422, str(error)) from None
    password_hash = await hash_password(body.password)

    if not await use_up(session, link):
        raise LINK_ENDED
    await session.execute(
        update(PasswordCredential)
        .where(PasswordCredential.user_id == link.user_id)
        .values(password_hash=password_hash, changed_at=func.now())
    )
    await session.execute(delete(LoginSession).where(LoginSession.user_id == link.user_id))
    # They proved who they are, so the guesses that led here no longer hold them up.
    username = await session.scalar(
        select(func.lower(User.username)).where(User.id == link.user_id)
    )
    await forget_attempts(session, LOGIN, username, client_address(request))
    await forget_attempts(session, LOGIN_ACCOUNT, username)
    await session.commit()
