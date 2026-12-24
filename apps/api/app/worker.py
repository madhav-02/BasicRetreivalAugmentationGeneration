"""Runs the background jobs, one at a time: python -m app.worker"""

import asyncio

from app.jobs import job_app
from app.logs import configure_logging
from app.recovery import watch


async def main() -> None:
    async with job_app.open_async():
        recovery = asyncio.create_task(watch())
        try:
            await job_app.run_worker_async(concurrency=1)
        finally:
            recovery.cancel()
            await asyncio.wait({recovery})


if __name__ == "__main__":
    configure_logging("worker")
    asyncio.run(main())
