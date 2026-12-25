from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import AuthToken, LoginSession, OAuthAccount, PasswordCredential, User


def add_user(session: Session, email: str = "sam@example.com") -> User:
    user = User(email=email, name="Sam")
    session.add(user)
    session.flush()
    return user


def test_an_email_belongs_to_one_person_however_it_is_typed(session: Session) -> None:
    add_user(session, "sam@example.com")
    with pytest.raises(IntegrityError, match="uq_users_email_lower"):
        add_user(session, "Sam@Example.com")


def test_a_google_account_belongs_to_one_person(session: Session) -> None:
    for email in ("sam@example.com", "alex@example.com"):
        user = add_user(session, email)
        session.add(OAuthAccount(provider="google", provider_account_id="123", user_id=user.id))
        session.expunge(user)
    with pytest.raises(IntegrityError, match="pk_oauth_accounts"):
        session.flush()


def test_a_raw_code_is_refused_where_its_hash_belongs(session: Session) -> None:
    user = add_user(session)
    now = datetime.now(UTC)
    session.add(LoginSession(user_id=user.id, token_hash=b"a code, not a hash", expires_at=now))
    with pytest.raises(IntegrityError, match="ck_sessions_token_hash"):
        session.flush()


def test_deleting_a_person_removes_every_way_to_log_in(session: Session) -> None:
    user = add_user(session)
    now = datetime.now(UTC)
    session.add_all(
        [
            PasswordCredential(user_id=user.id, password_hash="hash"),
            OAuthAccount(provider="google", provider_account_id="123", user_id=user.id),
            LoginSession(user_id=user.id, token_hash=b"a" * 32, expires_at=now),
            AuthToken(
                user_id=user.id, purpose="reset_password", token_hash=b"b" * 32, expires_at=now
            ),
        ]
    )
    session.flush()

    session.execute(delete(User).where(User.id == user.id))

    for table in (PasswordCredential, OAuthAccount, LoginSession, AuthToken):
        assert session.scalar(select(func.count()).select_from(table)) == 0
