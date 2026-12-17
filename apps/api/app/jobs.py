"""Background jobs, queued in Postgres and run by a separate worker process."""

import logging

from procrastinate import App, PsycopgConnector

from app.settings import get_settings

logger = logging.getLogger(__name__)


def _connector() -> PsycopgConnector:
    settings = get_settings()
    return PsycopgConnector(
        kwargs={
            "host": settings.postgres_host,
            "port": settings.postgres_port,
            "user": settings.postgres_user,
            "password": settings.postgres_password.get_secret_value(),
            "dbname": settings.postgres_db,
            # Queue tables live in their own schema, apart from the app's tables.
            "options": "-c search_path=jobs",
        }
    )


job_app = App(connector=_connector())


@job_app.task(name="ping")
async def ping() -> str:
    """Does nothing except prove the worker is running."""
    logger.info("pong")
    return "pong"
