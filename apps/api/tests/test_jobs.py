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


async def run_jobs() -> list[Status]:
    async with job_app.open_async():
        ids = [await ping.defer_async(), await flaky.defer_async(), await broken.defer_async()]
        # A retry can be due a moment after the worker's last look at the queue, because the
        # database has its own clock. So keep running the worker until every job has finished.
        async with asyncio.timeout(10):
            while True:
                await job_app.run_worker_async(wait=False, install_signal_handlers=False)
                statuses = [await job_app.job_manager.get_job_status_async(i) for i in ids]
                if all(s in (Status.SUCCEEDED, Status.FAILED) for s in statuses):
                    return statuses
                await asyncio.sleep(0.05)


def test_jobs_run_retry_and_give_up(database: None) -> None:
    ok, retried, failed = asyncio.run(run_jobs())
    assert ok == Status.SUCCEEDED
    assert retried == Status.SUCCEEDED
    assert attempts == 3
    assert failed == Status.FAILED
