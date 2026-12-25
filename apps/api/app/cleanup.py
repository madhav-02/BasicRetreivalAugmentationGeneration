"""Clears away what the app no longer needs. The worker runs this once a day."""

import asyncio
import logging
import time
from pathlib import Path

from sqlalchemy import delete, func
from sqlalchemy.ext.asyncio import create_async_engine

from app import jobs
from app.db.models import AuthToken, LoginSession, RateLimit
from app.settings import get_settings

logger = logging.getLogger(__name__)

DAY_SECONDS = 24 * 60 * 60
# Long enough to look into something that went wrong.
KEEP_JOBS_DAYS = 30


async def watch() -> None:
    """Cleans up now, and then every day for as long as the worker runs."""
    while True:
        try:
            await delete_old_jobs()
            await delete_expired_logins()
            await asyncio.to_thread(delete_partial_uploads, get_settings().uploads_dir)
        except Exception as error:
            # Nothing depends on this having run, so tomorrow is soon enough.
            logger.warning("Could not clean up", extra={"fields": {"error": type(error).__name__}})
        await asyncio.sleep(DAY_SECONDS)


async def delete_old_jobs() -> None:
    """Forgets jobs that finished long ago. Their documents aren't touched."""
    await jobs.job_app.job_manager.delete_old_jobs(
        nb_hours=KEEP_JOBS_DAYS * 24, include_failed=True, include_cancelled=True
    )


async def delete_expired_logins() -> None:
    """Forgets logins, email links and counts of attempts that ran out. They had already
    stopped working."""
    engine = create_async_engine(get_settings().database_url)
    try:
        async with engine.begin() as connection:
            for table in (LoginSession, AuthToken):
                await connection.execute(delete(table).where(table.expires_at < func.now()))
            await connection.execute(delete(RateLimit).where(RateLimit.ends_at < func.now()))
    finally:
        await engine.dispose()


def delete_partial_uploads(uploads_dir: Path) -> None:
    """Deletes what is left of uploads that were cut off, for example by a power cut.

    A complete file is never deleted here, even if it belongs to no document: after an older
    backup is restored, it could be the only copy of something uploaded since.
    """
    for partial in uploads_dir.glob(".*.part"):
        if time.time() - partial.stat().st_mtime > DAY_SECONDS:
            partial.unlink(missing_ok=True)
            logger.info("Deleted an unfinished upload")
