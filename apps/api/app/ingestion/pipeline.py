"""Turns an uploaded file into searchable passages: read, split, embed, store.

Safe to run again on the same document. A document's passages are replaced in one
transaction, so a crash part way through never leaves it half indexed.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.db.models import Chunk, Document, DocumentStatus
from app.embeddings import Embedder
from app.files import MissingFileError, file_name
from app.ingestion.chunking import chunk_blocks
from app.ingestion.parsing import ParsedDocument, ParsingError
from app.ingestion.reading import parse_document
from app.storage import get_files

logger = logging.getLogger(__name__)

Parser = Callable[[Path], ParsedDocument]


async def ingest_document(
    engine: AsyncEngine,
    document_id: UUID,
    embedder: Embedder,
    parse: Parser = parse_document,
) -> None:
    """Indexes one document. A document the user must fix is marked failed with a reason.

    Errors that may pass with time, such as the embedding provider being down, are raised
    so the caller can try again later.
    """
    async with AsyncSession(engine, expire_on_commit=False) as session:
        document = await session.get(Document, document_id)
        if document is None:
            logger.info("Document %s was deleted before it could be indexed", document_id)
            return
        document.status = DocumentStatus.PROCESSING
        document.error = None
        await session.commit()

    logger.info(
        "Reading document %s",
        document_id,
        extra={"fields": {"kind": document.kind, "bytes": document.size_bytes}},
    )
    started = time.perf_counter()
    try:
        async with get_files().open(file_name(document.sha256, document.kind)) as path:
            # Reading a PDF takes seconds of CPU time, so keep it off the event loop.
            parsed = await asyncio.to_thread(parse, path)
    except MissingFileError:
        await mark_failed(engine, document_id, "The uploaded file is missing. Upload it again.")
        return
    except ParsingError as error:
        await mark_failed(engine, document_id, str(error))
        return

    read = time.perf_counter()
    chunks = chunk_blocks(parsed.blocks)
    logger.info(
        "Read document %s",
        document_id,
        extra={
            "fields": {
                "pages": parsed.page_count,
                "passages": len(chunks),
                "ms": round((read - started) * 1000),
            }
        },
    )
    title = Path(document.filename).stem
    embeddings = await embedder.embed([c.text_to_embed(title) for c in chunks], "document")

    embedded = time.perf_counter()

    async with AsyncSession(engine) as session, session.begin():
        # Locking the row also stops a second run of this document from interleaving.
        locked = await session.scalar(
            select(Document.id).where(Document.id == document_id).with_for_update()
        )
        if locked is None:
            logger.info("Document %s was deleted while it was being indexed", document_id)
            return
        await session.execute(delete(Chunk).where(Chunk.document_id == document_id))
        await session.execute(
            insert(Chunk),
            [
                {
                    "document_id": document_id,
                    "position": chunk.position,
                    "text": chunk.text,
                    "headings": list(chunk.headings),
                    "page_start": chunk.page_start,
                    "page_end": chunk.page_end,
                    "embedding": vector,
                    "embedding_model": embedder.model,
                }
                for chunk, vector in zip(chunks, embeddings.vectors, strict=True)
            ],
        )
        await session.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(status=DocumentStatus.READY, page_count=parsed.page_count, error=None)
        )
    logger.info(
        "Document %s is ready",
        document_id,
        extra={
            "fields": {
                "tokens": embeddings.tokens,
                "embedding_ms": round((embedded - read) * 1000),
                "total_ms": round((time.perf_counter() - started) * 1000),
            }
        },
    )


async def mark_failed(engine: AsyncEngine, document_id: UUID, reason: str) -> None:
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(status=DocumentStatus.FAILED, error=reason)
        )
    # Not the reason, which can quote a provider's reply. The app shows it with the document.
    logger.warning("Document %s failed", document_id)
