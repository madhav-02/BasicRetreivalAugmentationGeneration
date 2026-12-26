import asyncio
import hashlib
import shutil
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import create_engine, delete, insert, select
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import Session

from app.db.models import EMBEDDING_DIMENSIONS, Chunk, Document, DocumentStatus
from app.embeddings import EmbeddingError, Embeddings, InputType
from app.ingestion.parsing import Block, ParsedDocument, ParsingError
from app.ingestion.pipeline import Parser, ingest_document
from app.settings import get_settings
from tests.conftest import OWNER

HANDBOOK = Path(__file__).parent / "fixtures" / "handbook.pdf"


class FakeEmbedder:
    model = "fake-embedder"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[list[str], InputType]] = []

    async def embed(self, texts: Sequence[str], input_type: InputType) -> Embeddings:
        self.calls.append((list(texts), input_type))
        if self.fail:
            raise EmbeddingError("Voyage is down")
        return Embeddings([[i / 100] * EMBEDDING_DIMENSIONS for i in range(len(texts))], 7)


def fake_parser(*blocks: Block, pages: int = 2) -> Parser:
    return lambda path: ParsedDocument(pages, blocks)


def failing_parser(path: Path) -> ParsedDocument:
    raise ParsingError("This PDF is password protected")


# Under different parts, so the chunker keeps them as separate passages.
LEAVE = Block("text", "Staff get 25 days of annual leave.", ("Part 1", "Leave"), 1, 1)
TAXIS = Block("text", "Taxis are paid up to $45 a day.", ("Part 2", "Expenses"), 2, 2)


def add_document(uploads_dir: Path, source: Path | None = HANDBOOK) -> UUID:
    """Stores a document as an upload would, optionally without its file."""
    data = HANDBOOK.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    if source is not None:
        uploads_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, uploads_dir / f"{sha256}.pdf")
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        document_id = connection.execute(
            insert(Document)
            .values(
                user_id=OWNER,
                filename="Staff handbook.pdf",
                sha256=sha256,
                size_bytes=len(data),
            )
            .returning(Document.id)
        ).scalar_one()
    engine.dispose()
    return document_id


def ingest(document_id: UUID, embedder: FakeEmbedder, parse: Parser | None = None) -> None:
    async def run() -> None:
        engine = create_async_engine(get_settings().database_url)
        try:
            if parse is None:
                await ingest_document(engine, document_id, embedder)
            else:
                await ingest_document(engine, document_id, embedder, parse)
        finally:
            await engine.dispose()

    asyncio.run(run())


def load(document_id: UUID) -> tuple[Document, list[Chunk]]:
    engine = create_engine(get_settings().database_url)
    with Session(engine) as session:
        document = session.get_one(Document, document_id)
        chunks = list(
            session.scalars(
                select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.position)
            )
        )
    engine.dispose()
    return document, chunks


def test_document_becomes_ready_with_its_passages(uploads_dir: Path) -> None:
    document_id = add_document(uploads_dir)
    embedder = FakeEmbedder()
    ingest(document_id, embedder, fake_parser(LEAVE, TAXIS))

    document, chunks = load(document_id)
    assert document.status == DocumentStatus.READY
    assert document.page_count == 2
    assert document.error is None
    assert [(c.position, c.text, c.headings, c.page_start) for c in chunks] == [
        (0, LEAVE.text, ["Part 1", "Leave"], 1),
        (1, TAXIS.text, ["Part 2", "Expenses"], 2),
    ]
    assert all(c.embedding_model == "fake-embedder" for c in chunks)
    assert chunks[1].embedding[0] == pytest.approx(0.01)


def test_embedded_text_names_the_document_and_section(uploads_dir: Path) -> None:
    document_id = add_document(uploads_dir)
    embedder = FakeEmbedder()
    ingest(document_id, embedder, fake_parser(LEAVE))
    [(texts, input_type)] = embedder.calls
    assert input_type == "document"
    assert texts == [f"Staff handbook > Part 1 > Leave\n\n{LEAVE.text}"]


def test_running_twice_replaces_passages_instead_of_adding(uploads_dir: Path) -> None:
    document_id = add_document(uploads_dir)
    ingest(document_id, FakeEmbedder(), fake_parser(LEAVE, TAXIS))
    ingest(document_id, FakeEmbedder(), fake_parser(LEAVE, TAXIS))
    _, chunks = load(document_id)
    assert len(chunks) == 2

    # A changed result replaces the old passages entirely.
    ingest(document_id, FakeEmbedder(), fake_parser(TAXIS))
    _, chunks = load(document_id)
    assert [c.text for c in chunks] == [TAXIS.text]


def test_unreadable_pdf_fails_with_the_reason(uploads_dir: Path) -> None:
    document_id = add_document(uploads_dir)
    embedder = FakeEmbedder()
    ingest(document_id, embedder, failing_parser)
    document, chunks = load(document_id)
    assert document.status == DocumentStatus.FAILED
    assert document.error == "This PDF is password protected"
    assert chunks == []
    assert embedder.calls == []


def test_missing_file_fails_with_the_reason(uploads_dir: Path) -> None:
    document_id = add_document(uploads_dir, source=None)
    ingest(document_id, FakeEmbedder(), fake_parser(LEAVE))
    document, _ = load(document_id)
    assert document.status == DocumentStatus.FAILED
    assert document.error is not None
    assert "missing" in document.error


def test_embedding_outage_is_raised_and_keeps_old_passages(uploads_dir: Path) -> None:
    document_id = add_document(uploads_dir)
    ingest(document_id, FakeEmbedder(), fake_parser(LEAVE))

    with pytest.raises(EmbeddingError):
        ingest(document_id, FakeEmbedder(fail=True), fake_parser(TAXIS))
    document, chunks = load(document_id)
    assert document.status == DocumentStatus.PROCESSING  # the job decides what happens next
    assert [c.text for c in chunks] == [LEAVE.text]


def test_deleted_document_is_skipped(uploads_dir: Path) -> None:
    document_id = add_document(uploads_dir)
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        connection.execute(delete(Document).where(Document.id == document_id))
    engine.dispose()
    embedder = FakeEmbedder()
    ingest(document_id, embedder, fake_parser(LEAVE))
    assert embedder.calls == []


def test_real_pdf_is_indexed_by_section_and_page(uploads_dir: Path) -> None:
    document_id = add_document(uploads_dir)
    ingest(document_id, FakeEmbedder())
    document, chunks = load(document_id)
    assert document.status == DocumentStatus.READY
    assert document.page_count == 3
    assert [(c.headings, c.page_start) for c in chunks] == [(["1 Leave"], 1), (["2 Expenses"], 2)]
    # Small sub-sections share a passage, with their own headings kept in its text.
    assert "1.1 Annual leave" in chunks[0].text
    assert "| Taxi " in chunks[1].text  # the expenses table
