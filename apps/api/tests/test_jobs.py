import asyncio

from procrastinate import RetryStrategy
from procrastinate.jobs import Status

from app.jobs import job_app, ping

attempts = 0


@job_app.task(name="test_flaky", retry=RetryStrategy(max_attempts=3))
async def flaky() -> None:
    global attempts
    attempts += 1
    if attempts < 3:
        raise RuntimeError("temporary failure")


@job_app.task(name="test_broken", retry=RetryStrategy(max_attempts=2))
async def broken() -> None:
    raise RuntimeError("permanent failure")


async def run_jobs() -> tuple[Status, Status, Status]:
    async with job_app.open_async():
        ids = [await ping.defer_async(), await flaky.defer_async(), await broken.defer_async()]
        await job_app.run_worker_async(wait=False, install_signal_handlers=False)
        ok, retried, failed = [await job_app.job_manager.get_job_status_async(i) for i in ids]
        return ok, retried, failed


def test_jobs_run_retry_and_give_up(database: None) -> None:
    ok, retried, failed = asyncio.run(run_jobs())
    assert ok == Status.SUCCEEDED
    assert retried == Status.SUCCEEDED
    assert attempts == 3
    assert failed == Status.FAILED
