import asyncio
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from app import cleanup, jobs
from app.db.models import AuthToken, LoginSession, User
from app.settings import get_settings
from tests.test_recovery import empty_queue, sql

__all__ = ["empty_queue"]  # a fixture, used by name


def test_only_old_unfinished_uploads_are_deleted(tmp_path: Path) -> None:
    old = time.time() - 2 * cleanup.DAY_SECONDS
    for name in (".old.part", "finished.pdf"):
        (tmp_path / name).touch()
        os.utime(tmp_path / name, (old, old))
    (tmp_path / ".uploading-now.part").touch()
    cleanup.delete_partial_uploads(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == [".uploading-now.part", "finished.pdf"]


@pytest.mark.usefixtures("empty_queue")
def test_only_jobs_that_finished_long_ago_are_deleted() -> None:
    async def run() -> list[str]:
        async with jobs.job_app.open_async():
            old, recent, waiting = [await jobs.ping.defer_async() for _ in range(3)]
            sql(
                "UPDATE jobs.procrastinate_jobs SET status = 'doing' WHERE id IN (:a, :b)",
                a=old,
                b=recent,
            )
            sql(
                "UPDATE jobs.procrastinate_jobs SET status = 'failed' WHERE id IN (:a, :b)",
                a=old,
                b=recent,
            )
            sql(
                "UPDATE jobs.procrastinate_events SET at = now() - interval '31 days'"
                " WHERE job_id IN (:a, :b)",
                a=old,
                b=waiting,
            )
            await cleanup.delete_old_jobs()
            left = [job.id for job in await jobs.job_app.job_manager.list_jobs_async()]
            names = {old: "old", recent: "recent", waiting: "waiting"}
            return [names[i] for i in left if i is not None]

    assert sorted(asyncio.run(run())) == ["recent", "waiting"]


@pytest.mark.usefixtures("database")
def test_only_expired_logins_and_links_are_deleted() -> None:
    now = datetime.now(UTC)
    expired, valid = now - timedelta(hours=1), now + timedelta(hours=1)
    engine = create_engine(get_settings().database_url)
    try:
        with Session(engine) as session:
            user = User(email="cleanup@example.com", name="Sam")
            session.add(user)
            session.flush()
            for token_hash, expires_at in ((b"a" * 32, expired), (b"b" * 32, valid)):
                values = {"user_id": user.id, "token_hash": token_hash, "expires_at": expires_at}
                session.add_all(
                    [LoginSession(**values), AuthToken(purpose="verify_email", **values)]
                )
            session.commit()

        asyncio.run(cleanup.delete_expired_logins())

        with Session(engine) as session:
            assert session.scalars(select(LoginSession.token_hash)).all() == [b"b" * 32]
            assert session.scalars(select(AuthToken.token_hash)).all() == [b"b" * 32]
    finally:
        with Session(engine) as session:
            session.execute(delete(User).where(User.email == "cleanup@example.com"))
            session.commit()
        engine.dispose()
