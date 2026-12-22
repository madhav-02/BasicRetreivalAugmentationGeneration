import asyncio
import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from starlette.datastructures import UploadFile

from app.db.models import Document, DocumentStatus
from app.db.session import SessionDep
from app.ingestion.storage import EmptyFileError, FileTooLargeError, NotAPdfError, save_pdf
from app.jobs import ingest
from app.settings import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])

MAX_FILENAME_LENGTH = 255
# Room for the form's own boundaries and headers around the file.
FORM_OVERHEAD = 16 * 1024

# The form is read by hand (see upload_document), so describe it for the API docs.
UPLOAD_FORM: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    size_bytes: int
    status: DocumentStatus
    error: str | None
    page_count: int | None
    created_at: datetime


def display_name(filename: str | None) -> str:
    """A safe name to show. It is never used as a path."""
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if c.isprintable()).strip()
    return name[:MAX_FILENAME_LENGTH] or "Untitled.pdf"


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    openapi_extra=UPLOAD_FORM,
    responses={
        400: {"description": "No file, or an empty file"},
        409: {"description": "This file was already uploaded"},
        411: {"description": "Upload size not declared"},
        413: {"description": "File too large"},
        415: {"description": "Not a PDF"},
        503: {"description": "Indexing could not be started"},
    },
)
async def upload_document(request: Request, session: SessionDep) -> DocumentOut:
    settings = get_settings()
    too_large = HTTPException(413, f"Files can be up to {settings.max_upload_mb} MB")

    # Check the declared size before reading the form, so a huge upload is refused
    # up front. A file parameter would make FastAPI read the whole body first.
    declared = request.headers.get("content-length", "")
    if not declared.isdecimal():
        raise HTTPException(411, "Upload size not declared")
    if int(declared) > settings.max_upload_bytes + FORM_OVERHEAD:
        raise too_large

    async with request.form(max_files=1, max_fields=1) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(400, "Choose a file to upload")
        try:
            saved = await asyncio.to_thread(
                save_pdf, file.file, settings.uploads_dir, settings.max_upload_bytes
            )
        except EmptyFileError:
            raise HTTPException(400, "This file is empty") from None
        except NotAPdfError:
            raise HTTPException(415, "Only PDF files are supported") from None
        except FileTooLargeError:
            raise too_large from None
        filename = display_name(file.filename)

    # The database decides what is a duplicate, so two uploads at once can't both win.
    document = await session.scalar(
        insert(Document)
        .values(filename=filename, sha256=saved.sha256, size_bytes=saved.size_bytes)
        .on_conflict_do_nothing(index_elements=[Document.sha256])
        .returning(Document)
    )
    await session.commit()
    if document is None:
        existing = await session.scalar(
            select(Document.filename).where(Document.sha256 == saved.sha256)
        )
        raise HTTPException(409, f"This file was already uploaded as “{existing}”")

    # The lock stops two jobs for the same document from running at once.
    try:
        await ingest.configure(lock=str(document.id)).defer_async(document_id=str(document.id))
    except Exception:
        # Without a job the document would wait forever, so forget it. Uploading the file
        # again then works instead of being refused as a duplicate.
        logger.exception("Could not queue indexing for document %s", document.id)
        await session.execute(delete(Document).where(Document.id == document.id))
        await session.commit()
        raise HTTPException(503, "Indexing could not be started. Try again.") from None
    return DocumentOut.model_validate(document)


@router.get("")
async def list_documents(session: SessionDep) -> list[DocumentOut]:
    """Every document, newest first, with its indexing status."""
    documents = await session.scalars(
        select(Document).order_by(Document.created_at.desc(), Document.id.desc())
    )
    return [DocumentOut.model_validate(d) for d in documents]
