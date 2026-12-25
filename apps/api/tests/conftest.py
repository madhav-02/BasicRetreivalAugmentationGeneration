import hashlib
import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Set before anything reads settings, so tests never touch the real database.
os.environ["POSTGRES_DB"] = "rag_test"
# Not yours, so no test can depend on it or spend anything. GitHub has none either.
os.environ["VOYAGE_API_KEY"] = "not-a-real-key"
# Nor can any test send an email.
os.environ["RESEND_API_KEY"] = "not-a-real-key"
os.environ["SMTP_HOST"] = "127.0.0.1"
os.environ["SMTP_PORT"] = "9"
# Stand-ins too: no test talks to Google.
os.environ["GOOGLE_CLIENT_ID"] = "test-client"
os.environ["GOOGLE_CLIENT_SECRET"] = "not-a-real-secret"  # noqa: S105
# The test client sends requests to "testserver".
os.environ["ALLOWED_HOSTS"] = '["127.0.0.1", "localhost", "[::1]", "api", "testserver"]'

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, insert, text
from sqlalchemy.orm import Session

from app.db.models import LoginSession, User
from app.main import app
from app.settings import get_settings


@pytest.fixture(scope="session")
def alembic_config() -> Config:
    return Config(Path(__file__).parent.parent / "alembic.ini")


@pytest.fixture(scope="session")
def database(alembic_config: Config) -> None:
    """A freshly created and migrated test database."""
    admin_url = get_settings().database_url.set(database="postgres")
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text("DROP DATABASE IF EXISTS rag_test WITH (FORCE)"))
        connection.execute(text("CREATE DATABASE rag_test"))
    engine.dispose()
    command.upgrade(alembic_config, "head")


@pytest.fixture
def login(database: None) -> Iterator[dict[str, str]]:
    """The cookie of someone who is logged in."""
    code = "the-code-in-the-cookie"
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        user = {
            "email": "tester@example.com",
            "name": "Tester",
            "email_verified_at": datetime.now(UTC),
        }
        user_id = connection.scalar(insert(User).values(user).returning(User.id))
        session = {
            "user_id": user_id,
            "token_hash": hashlib.sha256(code.encode()).digest(),
            "expires_at": datetime.now(UTC) + timedelta(hours=1),
        }
        connection.execute(insert(LoginSession).values(session))
    yield {"session": code}
    with engine.begin() as connection:
        connection.execute(delete(User).where(User.id == user_id))
    engine.dispose()


@pytest.fixture
def client(login: dict[str, str]) -> Iterator[TestClient]:
    """A browser that is logged in."""
    with TestClient(app, cookies=login) as test_client:
        yield test_client


@pytest.fixture
def uploads_dir(database: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Sends uploads to a temporary folder, and removes uploaded documents afterwards."""
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    yield tmp_path / "uploads"
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE documents CASCADE"))
    engine.dispose()


@pytest.fixture
def session(database: None) -> Iterator[Session]:
    """A database session whose changes are undone after the test."""
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection, connection.begin() as transaction:
        with Session(connection, join_transaction_mode="create_savepoint") as db_session:
            yield db_session
        transaction.rollback()
    engine.dispose()
