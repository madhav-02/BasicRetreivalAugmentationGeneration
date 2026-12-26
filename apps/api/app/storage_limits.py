"""Keeps uploaded files under a limit: each person's, and everyone's together.

R2 charges for what goes over its free 10 GB and can't be told to stop, so the app has to.
"""

from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Document
from app.ingestion.checks import CheckedFile
from app.settings import get_settings

MB = 1024 * 1024

# Any number, as long as nothing else in this database locks the same one.
LOCK = 5_040_505


class StorageLimitError(Exception):
    """There is no room for a file. The message is written for the user."""


class PersonalLimitError(StorageLimitError):
    pass


async def lock_storage(session: AsyncSession) -> None:
    """Until the next commit, nobody else can add a file. Otherwise two uploads at once could
    both take the last of the room."""
    await session.execute(select(func.pg_advisory_xact_lock(LOCK)))


async def check_room(session: AsyncSession, user_id: UUID, file: CheckedFile) -> None:
    """Raises StorageLimitError if the file doesn't fit. One that is already there takes no
    more room, so it is left out of what is used."""
    settings = get_settings()
    mine = await session.scalar(
        select(func.coalesce(func.sum(Document.size_bytes), 0)).where(
            Document.user_id == user_id, Document.sha256 != file.sha256
        )
    )
    limit = settings.max_storage_mb_per_person
    if (mine or 0) + file.size_bytes > limit * MB:
        raise PersonalLimitError(
            f"Your documents can take up {limit} MB in all, and this one doesn't fit. "
            "Delete some you no longer need."
        )

    # People who uploaded the same file share it, so it counts once.
    same = and_(Document.sha256 == file.sha256, Document.kind == file.kind)
    files = (
        select(Document.sha256, Document.kind, Document.size_bytes).where(~same).distinct()
    ).subquery()
    everyone = await session.scalar(select(func.coalesce(func.sum(files.c.size_bytes), 0)))
    if (everyone or 0) + file.size_bytes > settings.max_storage_mb * MB:
        raise StorageLimitError("The app has no room for more documents right now.")
