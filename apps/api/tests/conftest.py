import os
from collections.abc import Iterator
from pathlib import Path

# Set before anything reads settings, so tests never touch the real database.
os.environ["POSTGRES_DB"] = "rag_test"
# Not yours, so no test can depend on it or spend anything. GitHub has none either.
os.environ["VOYAGE_API_KEY"] = "not-a-real-key"
# The test client sends requests to "testserver".
os.environ["ALLOWED_HOSTS"] = '["127.0.0.1", "localhost", "[::1]", "api", "testserver"]'

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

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
def client(database: None) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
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
