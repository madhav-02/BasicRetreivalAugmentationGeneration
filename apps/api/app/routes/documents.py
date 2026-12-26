"""Your documents. Someone else's are treated as if they didn't exist, so that nobody can
find out whether they do."""

import asyncio
import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile
from starlette.responses import FileResponse, Response

from app.db.models import Document, DocumentStatus, MessageCitation
from app.db.session import SessionDep
from app.ingestion.storage import (
    EmptyFileError,
    FileTooLargeError,
    UnsupportedFileError,
    document_path,
    save_file,
)
from app.jobs import queue_ingest
from app.logins import ConfirmedUser
from app.pages import PageError, PageNotFoundError, draw_page
from app.settings import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])

NOT_FOUND = HTTPException(404, "This document doesn't exist any more")
JUST_DELETED = HTTPException(409, "This file was just deleted. Upload it again.")
NOT_QUEUED = HTTPException(503, "Indexing could not be started. Try again.")

UNSUPPORTED = "Only PDF, Word (.docx), Markdown (.md) and text (.txt) files are supported"

# How a browser is told to treat each kind of file. Markdown counts as text, so it is shown
# as it was written.
MEDIA_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "md": "text/plain",
    "txt": "text/plain",
}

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
    kind: str  # pdf, docx, md or txt
    size_bytes: int
    status: DocumentStatus
    error: str | None
    page_count: int | None
    created_at: datetime


def display_name(filename: str | None) -> str:
    """A safe name to show. It is never used as a path."""
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if c.isprintable()).strip()
    return name[:MAX_FILENAME_LENGTH] or "Untitled"


async def queue_indexing(document_id: UUID) -> bool:
    try:
        await queue_ingest(document_id)
    except Exception:
        logger.exception("Could not queue indexing for document %s", document_id)
        return False
    logger.info("Document %s is queued for indexing", document_id)
    return True


async def _lock_file(session: AsyncSession, sha256: str) -> None:
    """Until the next commit, nobody else can add or delete documents with this file."""
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(sha256, 0))))


async def _delete_unused_file(session: AsyncSession, sha256: str, kind: str) -> None:
    """Deletes the file, unless a document still uses it: anyone's, as they share it."""
    await _lock_file(session, sha256)
    in_use = exists().where(Document.sha256 == sha256, Document.kind == kind)
    if not await session.scalar(select(in_use)):
        path = document_path(get_settings().uploads_dir, sha256, kind)
        await asyncio.to_thread(path.unlink, missing_ok=True)
    await session.commit()


async def _find(session: AsyncSession, document_id: UUID, user_id: UUID) -> Document:
    document = await session.scalar(
        select(Document).where(Document.id == document_id, Document.user_id == user_id)
    )
    if document is None:
        raise NOT_FOUND
    return document


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    openapi_extra=UPLOAD_FORM,
    responses={
        400: {"description": "No file, or an empty file"},
        409: {"description": "This file was already uploaded"},
        411: {"description": "Upload size not declared"},
        413: {"description": "File too large"},
        415: {"description": "Not a kind of file that can be read"},
        503: {"description": "Indexing could not be started"},
    },
)
async def upload_document(
    request: Request, user: ConfirmedUser, session: SessionDep
) -> DocumentOut:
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
                save_file,
                file.file,
                file.filename or "",
                settings.uploads_dir,
                settings.max_upload_bytes,
            )
        except EmptyFileError:
            raise HTTPException(400, "This file is empty") from None
        except UnsupportedFileError:
            raise HTTPException(415, UNSUPPORTED) from None
        except FileTooLargeError:
            raise too_large from None
        filename = display_name(file.filename)

    # Someone else may have deleted the same file since it was saved a moment ago.
    await _lock_file(session, saved.sha256)
    path = document_path(settings.uploads_dir, saved.sha256, saved.kind)
    if not await asyncio.to_thread(path.is_file):
        raise JUST_DELETED

    # The database decides what is a duplicate, so two uploads at once can't both win.
    document = await session.scalar(
        insert(Document)
        .values(
            user_id=user.id,
            filename=filename,
            sha256=saved.sha256,
            size_bytes=saved.size_bytes,
            kind=saved.kind,
        )
        .on_conflict_do_nothing(index_elements=[Document.user_id, Document.sha256])
        .returning(Document)
    )
    await session.commit()
    if document is None:
        existing = await session.scalar(
            select(Document.filename).where(
                Document.user_id == user.id, Document.sha256 == saved.sha256
            )
        )
        # The same text as both .md and .txt: this copy may belong to no document.
        await _delete_unused_file(session, saved.sha256, saved.kind)
        if existing is None:
            raise JUST_DELETED
        raise HTTPException(409, f"This file was already uploaded as “{existing}”")

    if not await queue_indexing(document.id):
        # Without a job the document would wait forever, so forget it. Uploading the file
        # again then works instead of being refused as a duplicate.
        await session.execute(delete(Document).where(Document.id == document.id))
        await session.commit()
        await _delete_unused_file(session, saved.sha256, saved.kind)
        raise NOT_QUEUED
    return DocumentOut.model_validate(document)


@router.get("")
async def list_documents(user: ConfirmedUser, session: SessionDep) -> list[DocumentOut]:
    """Every document of yours, newest first, with its indexing status."""
    documents = await session.scalars(
        select(Document)
        .where(Document.user_id == user.id)
        .order_by(Document.created_at.desc(), Document.id.desc())
    )
    return [DocumentOut.model_validate(d) for d in documents]


@router.post(
    "/{document_id}/retry",
    responses={
        404: {"description": "No such document"},
        409: {"description": "It didn't fail, so there is nothing to retry"},
        503: {"description": "Indexing could not be started"},
    },
)
async def retry_document(
    document_id: UUID, user: ConfirmedUser, session: SessionDep
) -> DocumentOut:
    """Indexes a document that failed again."""
    # Checked and changed in one step, so clicking twice can't queue it twice.
    document = await session.scalar(
        update(Document)
        .where(
            Document.id == document_id,
            Document.user_id == user.id,
            Document.status == DocumentStatus.FAILED,
        )
        .values(status=DocumentStatus.QUEUED, error=None)
        .returning(Document)
    )
    if document is None:
        await _find(session, document_id, user.id)
        raise HTTPException(409, "Only a document that failed can be tried again")
    await session.commit()
    if not await queue_indexing(document_id):
        document.status = DocumentStatus.FAILED
        document.error = "Indexing could not be started."
        await session.commit()
        raise NOT_QUEUED
    return DocumentOut.model_validate(document)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "No such document"}},
)
async def delete_document(document_id: UUID, user: ConfirmedUser, session: SessionDep) -> None:
    """Deletes a document: its passages, the text quoted from it in chats, and its file, unless
    someone else has the same one.

    Answers already written stay, and still name the file they came from. If it is being
    indexed, that work notices and stops without saving anything.
    """
    document = await _find(session, document_id, user.id)
    sha256, kind = document.sha256, document.kind
    await session.execute(
        update(MessageCitation)
        .where(MessageCitation.document_id == document_id)
        .values(text="", headings=[])
    )
    await session.execute(delete(Document).where(Document.id == document_id))
    await session.commit()
    await _delete_unused_file(session, sha256, kind)


async def page_image(sha256: str, kind: str, page: int, passage: str = "") -> Response:
    """A page of an uploaded file as an image, with `passage` highlighted where it is on it."""
    if kind != "pdf":
        raise HTTPException(404, "This kind of file has no pages")
    path = document_path(get_settings().uploads_dir, sha256, kind)
    try:
        image = await draw_page(path, page, passage)
    except PageNotFoundError:
        raise HTTPException(404, "There is no such page") from None
    except PageError as error:
        logger.warning("Page %d of %s: %s", page, path.name, error)
        raise HTTPException(500, "This page couldn't be shown") from None
    return Response(image, media_type="image/png")


@router.get(
    "/{document_id}/pages/{page}",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}}, "description": "The page as an image"},
        404: {"description": "No such document or page"},
    },
)
async def show_page(
    document_id: UUID, page: int, user: ConfirmedUser, session: SessionDep
) -> Response:
    document = await _find(session, document_id, user.id)
    sha256, kind = document.sha256, document.kind
    await session.commit()  # gives the connection back while the page is drawn
    return await page_image(sha256, kind, page)


@router.get(
    "/{document_id}/file",
    response_class=FileResponse,
    responses={404: {"description": "No such document"}},
)
async def read_file(document_id: UUID, user: ConfirmedUser, session: SessionDep) -> FileResponse:
    """The original file. Browsers show it, except a Word file, which they download."""
    document = await _find(session, document_id, user.id)
    path = document_path(get_settings().uploads_dir, document.sha256, document.kind)
    if not path.is_file():
        raise HTTPException(404, "The uploaded file is missing")
    return FileResponse(
        path,
        media_type=MEDIA_TYPES[document.kind],
        filename=document.filename,
        content_disposition_type="attachment" if document.kind == "docx" else "inline",
    )
