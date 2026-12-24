"""Picks up work that a crash left behind. The worker runs this next to its jobs.

A worker that is killed, runs out of memory or loses power can't say so: its job still looks
like it is running, and its document would stay "processing" forever. But workers also send
a heartbeat every 10 seconds, so a job whose worker has gone quiet can be started again.
"""

import asyncio
import logging
from uuid import UUID

from procrastinate.jobs import Job, Status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app import jobs
from app.db.models import Document, DocumentStatus
from app.ingestion.pipeline import mark_failed
from app.logs import request_context
from app.settings import get_settings

logger = logging.getLogger(__name__)

CHECK_SECONDS = 10
QUIET_SECONDS = 30  # three missed heartbeats

# However its runs end, a document gets this many more after the first. Without a limit, a
# file that crashes the worker would do it forever, and nothing else would be indexed.
MAX_RESTARTS = jobs.INGEST_RETRY.max_attempts or 0

GAVE_UP = (
    "Indexing was interrupted too many times. "
    "The file may be too large or complex to read. You can try again."
)

# Unfinished documents that no job is going to finish.
FORGOTTEN = text(
    "SELECT id FROM documents d WHERE status IN ('queued', 'processing') AND NOT EXISTS ("
    " SELECT 1 FROM jobs.procrastinate_jobs j WHERE j.task_name = 'ingest_document'"
    " AND j.status IN ('todo', 'doing') AND j.args->>'document_id' = d.id::text)"
)


async def watch() -> None:
    """Checks for as long as the worker runs."""
    engine = create_async_engine(get_settings().database_url)
    forgotten: set[UUID] = set()
    try:
        while True:
            try:
                await restart_crashed(engine)
                forgotten = await queue_forgotten(engine, forgotten)
            except Exception as error:
                # Most likely the database is away for a moment. The next check may work.
                logger.warning(
                    "Could not check for interrupted work",
                    extra={"fields": {"error": type(error).__name__}},
                )
            await asyncio.sleep(CHECK_SECONDS)
    finally:
        await engine.dispose()


async def restart_crashed(engine: AsyncEngine) -> None:
    """Puts jobs back in the queue if their worker died."""
    stalled = await jobs.job_app.job_manager.get_stalled_jobs(
        task_name=jobs.ingest.name, seconds_since_heartbeat=QUIET_SECONDS
    )
    for job in stalled:
        # After the computer was asleep, even this worker's own heartbeat looks old.
        if job.id not in jobs.running:
            request_id = job.task_kwargs.get("request_id")
            with request_context(str(request_id) if request_id else None):
                await _restart(engine, job)


async def _restart(engine: AsyncEngine, job: Job) -> None:
    manager = jobs.job_app.job_manager
    document_id = UUID(str(job.task_kwargs["document_id"]))
    async with AsyncSession(engine) as session:
        document = await session.get(Document, document_id)
    if document is None or document.status == DocumentStatus.READY:
        # Deleted, or it crashed after the last step. Either way there is nothing left to do.
        await manager.finish_job(job, Status.SUCCEEDED, delete_job=False)
    elif job.attempts >= MAX_RESTARTS:
        # The document first: if this is interrupted too, the job is found again.
        await mark_failed(engine, document_id, GAVE_UP)
        await manager.finish_job(job, Status.FAILED, delete_job=False)
    else:
        logger.warning(
            "Document %s was interrupted, starting it again",
            document_id,
            extra={"fields": {"restart": job.attempts + 1}},
        )
        await manager.retry_job(job)


async def queue_forgotten(engine: AsyncEngine, seen_before: set[UUID]) -> set[UUID]:
    """Queues documents that have no job, because the API stopped between saving an upload
    and queueing it. That normally takes an instant, so only those still without one since
    the last check are queued. Returns the rest, for the next check."""
    async with engine.connect() as connection:
        forgotten = set(await connection.scalars(FORGOTTEN))
    for document_id in forgotten & seen_before:
        logger.warning("Document %s was never queued, queueing it", document_id)
        await jobs.queue_ingest(document_id)
    return forgotten - seen_before
