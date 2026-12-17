"""Saves uploaded files to disk, named by a fingerprint of their contents."""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

READ_SIZE = 1024 * 1024
# PDF readers accept a little junk before the marker, so look beyond the first byte.
PDF_MARKER = b"%PDF-"
PDF_MARKER_WITHIN = 1024


class EmptyFileError(Exception):
    pass


class NotAPdfError(Exception):
    pass


class FileTooLargeError(Exception):
    pass


@dataclass(frozen=True)
class SavedFile:
    sha256: str
    size_bytes: int


def document_path(uploads_dir: Path, sha256: str) -> Path:
    return uploads_dir / f"{sha256}.pdf"


def save_pdf(source: BinaryIO, uploads_dir: Path, max_bytes: int) -> SavedFile:
    """Check and store a PDF. A half-written file never appears under its final name."""
    uploads_dir.mkdir(parents=True, exist_ok=True)
    temporary = uploads_dir / f".{uuid4()}.part"
    digest = hashlib.sha256()
    size = 0
    try:
        with temporary.open("xb") as target:
            while block := source.read(READ_SIZE):
                if size == 0 and PDF_MARKER not in block[:PDF_MARKER_WITHIN]:
                    raise NotAPdfError
                size += len(block)
                if size > max_bytes:
                    raise FileTooLargeError
                digest.update(block)
                target.write(block)
            if size == 0:
                raise EmptyFileError
            target.flush()
            os.fsync(target.fileno())
        saved = SavedFile(sha256=digest.hexdigest(), size_bytes=size)
        temporary.replace(document_path(uploads_dir, saved.sha256))
        return saved
    finally:
        temporary.unlink(missing_ok=True)
