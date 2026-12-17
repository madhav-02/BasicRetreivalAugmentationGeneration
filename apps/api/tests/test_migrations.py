from alembic import command
from alembic.config import Config


def test_migrations_reverse_and_match_models(database: None, alembic_config: Config) -> None:
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
    command.check(alembic_config)  # fails if models and migrations disagree
