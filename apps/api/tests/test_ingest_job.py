import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from uuid import UUID

import pytest
from procrastinate import RetryStrategy
from procrastinate.jobs import Status

from app import jobs
from app.db.models import DocumentStatus
from app.embeddings import Embedder, EmbeddingError, Embeddings, InputType
from tests.test_pipeline import FakeEmbedder, add_document, load


class FlakyEmbedder(FakeEmbedder):
    """Fails a set number of times, then works."""

    def __init__(self, failures: int, error: Exception | None = None) -> None:
        super().__init__()
        self.failures = failures
        self.error = error or EmbeddingError("Voyage is down")

    async def embed(self, texts: Sequence[str], input_type: InputType) -> Embeddings:
        if self.failures:
            self.failures -= 1
            self.calls.append((list(texts), input_type))
            raise self.error
        return await super().embed(texts, input_type)


@pytest.fixture
def embedder(monkeypatch: pytest.MonkeyPatch) -> FlakyEmbedder:
    """The embedder the job will use. Tests set how often it fails."""
    fake = FlakyEmbedder(failures=0)

    @asynccontextmanager
    async def make() -> AsyncIterator[Embedder]:
        yield fake

    def make_embedder() -> AbstractAsyncContextManager[Embedder]:
        return make()

    monkeypatch.setattr(jobs, "make_embedder", make_embedder)
    # The real job's rule, without the waits between attempts.
    monkeypatch.setattr(
        jobs.ingest,
        "retry_strategy",
        RetryStrategy(
            max_attempts=jobs.INGEST_RETRY.max_attempts,
            retry_exceptions=jobs.INGEST_RETRY.retry_exceptions,
        ),
    )
    return fake


async def run_ingest_job(document_id: UUID) -> Status:
    async with jobs.job_app.open_async():
        job_id = await jobs.ingest.defer_async(document_id=str(document_id))
        async with asyncio.timeout(60):
            while True:
                await jobs.job_app.run_worker_async(wait=False, install_signal_handlers=False)
                status = await jobs.job_app.job_manager.get_job_status_async(job_id)
                if status in (Status.SUCCEEDED, Status.FAILED):
                    return status
                await asyncio.sleep(0.05)


def test_job_indexes_the_document(uploads_dir: Path, embedder: FlakyEmbedder) -> None:
    document_id = add_document(uploads_dir)
    assert asyncio.run(run_ingest_job(document_id)) == Status.SUCCEEDED
    document, chunks = load(document_id)
    assert document.status == DocumentStatus.READY
    assert len(chunks) == 2


def test_embedding_outage_is_retried(uploads_dir: Path, embedder: FlakyEmbedder) -> None:
    embedder.failures = 2
    document_id = add_document(uploads_dir)
    assert asyncio.run(run_ingest_job(document_id)) == Status.SUCCEEDED
    assert len(embedder.calls) == 3
    document, _ = load(document_id)
    assert document.status == DocumentStatus.READY


def test_lasting_outage_marks_the_document_failed(
    uploads_dir: Path, embedder: FlakyEmbedder
) -> None:
    embedder.failures = 99
    document_id = add_document(uploads_dir)
    assert asyncio.run(run_ingest_job(document_id)) == Status.FAILED
    assert len(embedder.calls) == 4  # the first run and three retries
    document, _ = load(document_id)
    assert document.status == DocumentStatus.FAILED
    assert document.error == "Voyage is down"


def test_unexpected_error_fails_at_once_without_details(
    uploads_dir: Path, embedder: FlakyEmbedder
) -> None:
    embedder.failures = 99
    embedder.error = RuntimeError("internal detail")
    document_id = add_document(uploads_dir)
    assert asyncio.run(run_ingest_job(document_id)) == Status.FAILED
    assert len(embedder.calls) == 1
    document, _ = load(document_id)
    assert document.status == DocumentStatus.FAILED
    assert document.error == "Indexing failed unexpectedly."
