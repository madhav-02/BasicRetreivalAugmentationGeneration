"""Background jobs, queued in Postgres and run by a separate worker process."""

import logging
from contextlib import AbstractAsyncContextManager
from uuid import UUID

from procrastinate import App, JobContext, PsycopgConnector
from sqlalchemy.ext.asyncio import create_async_engine

from app.budget import SpendingLimitError
from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.ingestion.pipeline import ingest_document, mark_failed
from app.logs import current_request_id, request_context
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


# IDs of the jobs this process is working on, which recovery must leave alone.
running: set[int | None] = set()


def make_embedder() -> AbstractAsyncContextManager[Embedder]:
    """Replaced in tests, so they never call Voyage."""
    return VoyageEmbedder.from_settings()


# Not retried here: that would read the whole file again. The embedder waits out an outage
# itself, and app/recovery.py starts a job again if a crash stopped it.
@job_app.task(name="ingest_document", pass_context=True)
async def ingest(context: JobContext, document_id: str, request_id: str | None = None) -> None:
    """Reads, splits and embeds one uploaded document, then stores its passages. Its logs
    carry the ID of the request that uploaded it."""
    running.add(context.job.id)
    try:
        with request_context(request_id):
            await _ingest(UUID(document_id))
    finally:
        running.discard(context.job.id)


async def queue_ingest(document_id: UUID) -> None:
    # The lock stops two jobs for the same document from running at once.
    await ingest.configure(lock=str(document_id)).defer_async(
        document_id=str(document_id), request_id=current_request_id()
    )


async def _ingest(document_id: UUID) -> None:
    engine = create_async_engine(get_settings().database_url)
    try:
        async with make_embedder() as embedder:
            await ingest_document(engine, document_id, embedder)
    except Exception as error:
        logger.warning(
            "Document %s could not be indexed",
            document_id,
            extra={"fields": {"error": type(error).__name__}},
        )
        explained = isinstance(error, EmbeddingError | SpendingLimitError)
        reason = str(error) if explained else "Indexing failed unexpectedly."
        await mark_failed(engine, document_id, reason)
        raise
    finally:
        await engine.dispose()
