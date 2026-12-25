"""Runs the background jobs: python -m app.worker

Documents are read one at a time. Emails are sent next to that, so they don't have to wait.
"""

import asyncio

from app import cleanup, recovery
from app.jobs import EMAIL_QUEUE, job_app
from app.logs import configure_logging


async def main() -> None:
    async with job_app.open_async():
        chores = {asyncio.create_task(recovery.watch()), asyncio.create_task(cleanup.watch())}
        documents = asyncio.create_task(
            job_app.run_worker_async(name="documents", queues=["default"], concurrency=1)
        )
        # Only one of them can listen for the signal to stop.
        emails = asyncio.create_task(
            job_app.run_worker_async(
                name="emails", queues=[EMAIL_QUEUE], concurrency=1, install_signal_handlers=False
            )
        )
        try:
            # If either ends, so does this program, and Docker starts it again.
            await asyncio.wait({documents, emails}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            others = {*chores, documents, emails}
            for task in others:
                task.cancel()
            await asyncio.wait(others)
        for worker in (documents, emails):
            if not worker.cancelled():
                worker.result()  # raises what went wrong, if anything did


if __name__ == "__main__":
    configure_logging("worker")
    asyncio.run(main())
