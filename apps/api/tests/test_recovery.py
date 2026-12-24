import asyncio
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from procrastinate.jobs import Status
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app import jobs, recovery
from app.db.models import DocumentStatus
from app.settings import get_settings
from tests.test_ingest_job import FlakyEmbedder, embedder
from tests.test_pipeline import add_document, load

__all__ = ["embedder"]  # a fixture, used by name


def sql(statement: str, **values: object) -> None:
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        # The queue's triggers look for its types here.
        connection.execute(text("SET LOCAL search_path = public, jobs"))
        connection.execute(text(statement), values)
    engine.dispose()


@pytest.fixture(autouse=True)
def empty_queue(database: None) -> Iterator[None]:
    def clear() -> None:
        sql("TRUNCATE jobs.procrastinate_jobs, jobs.procrastinate_workers CASCADE")

    clear()
    yield
    clear()


def crash(job_id: int, *, quiet: int = 60, attempts: int = 0) -> None:
    """Leaves the job as a worker does that was killed this many seconds ago."""
    sql(
        "WITH dead AS (INSERT INTO jobs.procrastinate_workers (last_heartbeat)"
        " VALUES (now() - make_interval(secs => :quiet)) RETURNING id)"
        " UPDATE jobs.procrastinate_jobs SET status = 'doing', attempts = :attempts,"
        " worker_id = (SELECT id FROM dead) WHERE id = :job",
        quiet=quiet,
        attempts=attempts,
        job=job_id,
    )


def set_status(document_id: UUID, status: str) -> None:
    sql("UPDATE documents SET status = :status WHERE id = :id", status=status, id=document_id)


def run[T](step: Callable[[AsyncEngine], Awaitable[T]]) -> T:
    async def with_engine() -> T:
        engine = create_async_engine(get_settings().database_url)
        try:
            async with jobs.job_app.open_async():
                return await step(engine)
        finally:
            await engine.dispose()

    return asyncio.run(with_engine())


def recover(
    document_id: UUID, *, work: bool = False, before: Callable[[int], None] = crash
) -> Status:
    """Queues the document, lets `before` spoil the job, then checks for crashed jobs."""

    async def step(engine: AsyncEngine) -> Status:
        job_id = await jobs.ingest.defer_async(document_id=str(document_id))
        before(job_id)
        await recovery.restart_crashed(engine)
        if work:
            await jobs.job_app.run_worker_async(wait=False, install_signal_handlers=False)
        return await jobs.job_app.job_manager.get_job_status_async(job_id)

    return run(step)


def test_an_interrupted_document_is_finished(uploads_dir: Path, embedder: FlakyEmbedder) -> None:
    document_id = add_document(uploads_dir)
    set_status(document_id, "processing")
    assert recover(document_id, work=True) == Status.SUCCEEDED
    document, chunks = load(document_id)
    assert document.status == DocumentStatus.READY
    assert len(chunks) == 2


def test_a_busy_worker_is_left_alone(uploads_dir: Path) -> None:
    document_id = add_document(uploads_dir)
    assert recover(document_id, before=lambda job: crash(job, quiet=15)) == Status.DOING


def test_a_worker_does_not_restart_its_own_job_after_a_sleep(
    uploads_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fall_asleep(job_id: int) -> None:
        crash(job_id, quiet=3600)
        monkeypatch.setattr(jobs, "running", {job_id})

    assert recover(add_document(uploads_dir), before=fall_asleep) == Status.DOING


def test_a_file_that_keeps_crashing_the_worker_is_given_up_on(uploads_dir: Path) -> None:
    document_id = add_document(uploads_dir)
    last = recovery.MAX_RESTARTS
    assert recover(document_id, before=lambda job: crash(job, attempts=last - 1)) == Status.TODO
    assert recover(document_id, before=lambda job: crash(job, attempts=last)) == Status.FAILED
    document, _ = load(document_id)
    assert document.status == DocumentStatus.FAILED
    assert document.error == recovery.GAVE_UP


def test_finished_and_deleted_documents_are_not_indexed_again(uploads_dir: Path) -> None:
    document_id = add_document(uploads_dir)
    set_status(document_id, "ready")
    assert recover(document_id) == Status.SUCCEEDED
    assert recover(uuid4()) == Status.SUCCEEDED


def test_an_upload_that_was_never_queued_is_queued_once(
    uploads_dir: Path, embedder: FlakyEmbedder
) -> None:
    document_id = add_document(uploads_dir)

    async def step(engine: AsyncEngine) -> list[set[UUID]]:
        first = await recovery.queue_forgotten(engine, set())
        second = await recovery.queue_forgotten(engine, first)
        third = await recovery.queue_forgotten(engine, second)
        await jobs.job_app.run_worker_async(wait=False, install_signal_handlers=False)
        return [first, second, third]

    first, second, third = run(step)
    assert document_id in first  # may only just have been uploaded, so it waits
    assert document_id not in second | third
    assert load(document_id)[0].status == DocumentStatus.READY
    assert len(embedder.calls) == 1


def test_checking_survives_a_database_outage(monkeypatch: pytest.MonkeyPatch) -> None:
    checks = 0

    async def broken(engine: AsyncEngine) -> None:
        nonlocal checks
        checks += 1
        raise OSError("database is away")

    monkeypatch.setattr(recovery, "restart_crashed", broken)
    monkeypatch.setattr(recovery, "CHECK_SECONDS", 0)

    async def watch_briefly() -> None:
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.2):
                await recovery.watch()

    asyncio.run(watch_briefly())
    assert checks > 1
