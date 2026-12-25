"""Runs the background jobs, one at a time: python -m app.worker"""

import asyncio

from app import cleanup, recovery
from app.jobs import job_app
from app.logs import configure_logging


async def main() -> None:
    async with job_app.open_async():
        chores = {asyncio.create_task(recovery.watch()), asyncio.create_task(cleanup.watch())}
        try:
            await job_app.run_worker_async(concurrency=1)
        finally:
            for chore in chores:
                chore.cancel()
            await asyncio.wait(chores)


if __name__ == "__main__":
    configure_logging("worker")
    asyncio.run(main())
