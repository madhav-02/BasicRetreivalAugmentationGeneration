import hashlib
import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

# Set before anything reads settings, so tests never touch the real database.
os.environ["STAGE"] = "dev"
os.environ["POSTGRES_DB"] = "rag_test"
# Not yours, so no test can depend on it or spend anything. GitHub has none either.
os.environ["VOYAGE_API_KEY"] = "not-a-real-key"
os.environ["GEMINI_API_KEY"] = "not-a-real-key"
os.environ["ANSWER_MODEL"] = "gemini-3.5-flash-lite"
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
from sqlalchemy import Engine, create_engine, delete, insert, text
from sqlalchemy.orm import Session

from app.db.models import LoginSession, User
from app.main import app
from app.settings import Settings, get_settings

# From your .env, tests only take how to reach the database. Nothing else in it counts, even in
# a test that reads the settings again, so none can touch your bucket.
os.environ["POSTGRES_PASSWORD"] = get_settings().postgres_password.get_secret_value()
os.environ["POSTGRES_PORT"] = str(get_settings().postgres_port)
Settings.model_config["env_file"] = None
get_settings.cache_clear()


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


# Whose documents and chats they are in the tests, and someone else.
OWNER = UUID(int=1)
STRANGER = UUID(int=2)


def add_user(engine: Engine, user_id: UUID) -> dict[str, str]:
    """Someone who is logged in. Returns their cookie."""
    code = f"the code of {user_id}"
    with engine.begin() as connection:
        user = {
            "id": user_id,
            "email": "tester@example.com",
            "name": "Tester",
            "email_verified_at": datetime.now(UTC),
        }
        connection.execute(insert(User).values(user))
        session = {
            "user_id": user_id,
            "token_hash": hashlib.sha256(code.encode()).digest(),
            "expires_at": datetime.now(UTC) + timedelta(hours=1),
        }
        connection.execute(insert(LoginSession).values(session))
    return {"session": code}


@pytest.fixture
def login(database: None) -> Iterator[dict[str, str]]:
    """The cookie of OWNER, who is logged in."""
    engine = create_engine(get_settings().database_url)
    yield add_user(engine, OWNER)
    with engine.begin() as connection:
        connection.execute(delete(User).where(User.id == OWNER))
    engine.dispose()


@pytest.fixture
def client(login: dict[str, str]) -> Iterator[TestClient]:
    """A browser that is logged in."""
    with TestClient(app, cookies=login) as test_client:
        yield test_client


@pytest.fixture
def stranger(client: TestClient) -> Iterator[TestClient]:
    """Someone else's browser, talking to the same running app as `client`."""
    engine = create_engine(get_settings().database_url)
    other = TestClient(app, cookies=add_user(engine, STRANGER))
    other.portal = client.portal
    yield other
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM documents WHERE user_id = :id"), {"id": STRANGER})
        connection.execute(delete(User).where(User.id == STRANGER))
    engine.dispose()


@pytest.fixture
def uploads_dir(
    login: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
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
