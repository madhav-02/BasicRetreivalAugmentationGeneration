"""Signing up, logging in and logging out."""

import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import AfterValidator, BaseModel, ConfigDict
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert

from app.db.models import PasswordCredential, User
from app.db.session import SessionDep
from app.logins import CurrentUser, log_in, log_out
from app.passwords import (
    UnsuitablePasswordError,
    check_new_password,
    hash_password,
    is_outdated,
    verify_password,
)
from app.text import storable

router = APIRouter(prefix="/auth", tags=["auth"])

# Only catches typing mistakes. Whether the address exists can't be told from how it looks.
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s.]+")
MAX_EMAIL_LENGTH = 254
MAX_NAME_LENGTH = 80

TidyText = Annotated[str, AfterValidator(lambda text: storable(text).strip())]


# Lengths are checked below rather than here, because FastAPI's own replies to invalid
# requests repeat what was sent, and that would include the password.
class Login(BaseModel):
    email: TidyText
    password: str


class SignUp(Login):
    name: TidyText


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    name: str


@router.post(
    "/signup",
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {"description": "This email already has an account"},
        422: {"description": "The name, email or password can't be used"},
    },
)
async def sign_up(
    body: SignUp, request: Request, response: Response, session: SessionDep
) -> UserOut:
    if not 0 < len(body.name) <= MAX_NAME_LENGTH:
        raise HTTPException(422, f"Enter your name, in up to {MAX_NAME_LENGTH} characters")
    if len(body.email) > MAX_EMAIL_LENGTH or not EMAIL.fullmatch(body.email):
        raise HTTPException(422, "Enter a valid email address")
    try:
        await check_new_password(body.password)
    except UnsuitablePasswordError as error:
        raise HTTPException(422, str(error)) from None
    password_hash = await hash_password(body.password)

    # The database decides whether the email is taken, so two sign-ups at once can't both win.
    user = await session.scalar(
        insert(User)
        .values(email=body.email.lower(), name=body.name)
        .on_conflict_do_nothing(index_elements=[text("lower(email)")])
        .returning(User)
    )
    if user is None:
        raise HTTPException(409, "This email already has an account. Log in instead.")
    session.add(PasswordCredential(user_id=user.id, password_hash=password_hash))
    await log_in(session, request, response, user.id)
    return UserOut.model_validate(user)


@router.post("/login", responses={401: {"description": "Wrong email or password"}})
async def log_in_with_password(
    body: Login, request: Request, response: Response, session: SessionDep
) -> UserOut:
    found = (
        await session.execute(
            select(User, PasswordCredential)
            .join(PasswordCredential, PasswordCredential.user_id == User.id)
            .where(func.lower(User.email) == body.email.lower(), User.disabled_at.is_(None))
        )
    ).one_or_none()
    user, credential = found if found else (None, None)
    # Gives the database connection back while the password is checked, which is slow.
    await session.commit()

    # The same reply whatever was wrong, so it doesn't tell who has an account.
    correct = await verify_password(credential.password_hash if credential else None, body.password)
    if not correct or user is None or credential is None:
        raise HTTPException(401, "Email or password is incorrect")
    if is_outdated(credential.password_hash):
        credential.password_hash = await hash_password(body.password)
    await log_in(session, request, response, user.id)
    return UserOut.model_validate(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def log_out_here(request: Request, response: Response, session: SessionDep) -> None:
    """Logs out this browser. Fine to call when not logged in."""
    await log_out(session, request, response)


@router.get("/me", responses={401: {"description": "Not logged in"}})
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)
