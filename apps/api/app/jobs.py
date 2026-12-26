"""Background jobs, queued in Postgres and run by a separate worker process."""

import logging
from contextlib import AbstractAsyncContextManager, suppress
from uuid import UUID

from procrastinate import App, JobContext, PsycopgConnector, RetryStrategy
from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.budget import SpendingLimitError
from app.db.models import Document
from app.email_links import Purpose, send_link
from app.emails import EmailError, TemporaryEmailError
from app.embeddings import Embedder, EmbeddingError, VoyageEmbedder
from app.files import FilesError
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


def make_embedder(user_id: UUID | None) -> AbstractAsyncContextManager[Embedder]:
    """Replaced in tests, so they never call Voyage."""
    return VoyageEmbedder.from_settings(user_id=user_id)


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


# Has a worker of its own, so a password reset doesn't wait behind a long document.
EMAIL_QUEUE = "email"


# Tried again after 5 seconds, 25 seconds, 2 minutes and 10 minutes.
@job_app.task(
    name="send_email_link",
    queue=EMAIL_QUEUE,
    retry=RetryStrategy(max_attempts=5, exponential_wait=5, retry_exceptions={TemporaryEmailError}),
)
async def email_link(user_id: str | None, purpose: Purpose, request_id: str | None = None) -> None:
    """Does nothing without a user (see queue_email_link)."""
    with request_context(request_id):
        if user_id is None:
            return
        engine = create_async_engine(get_settings().database_url)
        try:
            await send_link(engine, UUID(user_id), purpose)
        except Exception as error:
            # Ours never repeat what the email service said, so they can be kept.
            reason = str(error) if isinstance(error, EmailError) else type(error).__name__
            logger.warning(
                "Could not send an email to user %s",
                user_id,
                extra={"fields": {"error": reason, "purpose": purpose}},
            )
            raise
        finally:
            await engine.dispose()


async def queue_email_link(user_id: UUID | None, purpose: Purpose) -> None:
    """Also queued when there is no such user, because a quicker reply would tell that there
    isn't. The job makes the code itself, so that it is never stored in the queue."""
    with suppress(AlreadyEnqueued):  # one is on its way
        await email_link.configure(queueing_lock=f"{purpose}:{user_id}").defer_async(
            user_id=str(user_id) if user_id else None,
            purpose=purpose,
            request_id=current_request_id(),
        )


async def queue_ingest(document_id: UUID) -> None:
    # The lock stops two jobs for the same document from running at once.
    await ingest.configure(lock=str(document_id)).defer_async(
        document_id=str(document_id), request_id=current_request_id()
    )


async def _ingest(document_id: UUID) -> None:
    engine = create_async_engine(get_settings().database_url)
    try:
        async with AsyncSession(engine) as session:
            owner = await session.scalar(select(Document.user_id).where(Document.id == document_id))
        async with make_embedder(owner) as embedder:
            await ingest_document(engine, document_id, embedder)
    except Exception as error:
        logger.warning(
            "Document %s could not be indexed",
            document_id,
            extra={"fields": {"error": type(error).__name__}},
        )
        explained = isinstance(error, EmbeddingError | SpendingLimitError | FilesError)
        reason = str(error) if explained else "Indexing failed unexpectedly."
        await mark_failed(engine, document_id, reason)
        raise
    finally:
        await engine.dispose()
