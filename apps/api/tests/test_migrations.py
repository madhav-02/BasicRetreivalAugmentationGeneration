from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.settings import get_settings


def test_migrations_reverse_and_match_models(database: None, alembic_config: Config) -> None:
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
    command.check(alembic_config)  # fails if models and migrations disagree


def test_what_had_no_owner_goes_to_the_first_account(
    database: None, alembic_config: Config
) -> None:
    command.downgrade(alembic_config, "0015")
    engine = create_engine(get_settings().database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (name, email, created_at) VALUES"
                    " ('second', 'b@example.com', now()),"
                    " ('first', 'a@example.com', now() - interval '1 day');"
                    "INSERT INTO documents (filename, sha256, size_bytes) VALUES ('a.pdf', 'a', 1);"
                    "INSERT INTO conversations (title) VALUES ('Leave');"
                    "INSERT INTO conversations (title, user_id)"
                    " SELECT 'Theirs', id FROM users WHERE name = 'second'"
                )
            )
        command.upgrade(alembic_config, "head")
        with engine.begin() as connection:
            owners = connection.execute(
                text(
                    "SELECT filename, name FROM documents JOIN users ON users.id = user_id UNION"
                    " SELECT title, name FROM conversations JOIN users ON users.id = user_id"
                )
            )
            assert {tuple(row) for row in owners} == {
                ("a.pdf", "first"),
                ("Leave", "first"),
                ("Theirs", "second"),
            }
            connection.execute(text("DELETE FROM documents; DELETE FROM users"))
    finally:
        engine.dispose()
        command.upgrade(alembic_config, "head")
