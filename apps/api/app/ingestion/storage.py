"""Checks uploaded files and saves them to disk, named by a fingerprint of their contents."""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal
from uuid import uuid4

READ_SIZE = 1024 * 1024
# PDF readers accept a little junk before the marker, so look beyond the first byte.
PDF_MARKER = b"%PDF-"
PDF_MARKER_WITHIN = 1024
ZIP_MARKER = b"PK\x03\x04"  # a Word file is a zip archive
UTF16_MARKERS = (b"\xff\xfe", b"\xfe\xff")

Kind = Literal["pdf", "docx", "md", "txt"]
KINDS: dict[str, Kind] = {".docx": "docx", ".md": "md", ".markdown": "md", ".txt": "txt"}


class EmptyFileError(Exception):
    pass


class UnsupportedFileError(Exception):
    pass


class FileTooLargeError(Exception):
    pass


@dataclass(frozen=True)
class SavedFile:
    sha256: str
    size_bytes: int
    kind: Kind


def document_path(uploads_dir: Path, sha256: str, kind: str) -> Path:
    return uploads_dir / f"{sha256}.{kind}"


def detect_kind(filename: str, start: bytes) -> Kind:
    """What kind of file this is by its name, checked against how its contents start.
    Any other name has to be a PDF."""
    kind = KINDS.get(Path(filename).suffix.lower(), "pdf")
    match kind:
        case "pdf":
            matches = PDF_MARKER in start[:PDF_MARKER_WITHIN]
        case "docx":
            matches = start.startswith(ZIP_MARKER)
        case _:
            # Only UTF-16 text contains zero bytes. Otherwise they mean it isn't text.
            matches = b"\x00" not in start or start.startswith(UTF16_MARKERS)
    if not matches:
        raise UnsupportedFileError
    return kind


def save_file(source: BinaryIO, filename: str, uploads_dir: Path, max_bytes: int) -> SavedFile:
    """Check and store a file. A half-written one never appears under its final name.
    `filename` only tells what kind it is, and is never used as a path."""
    uploads_dir.mkdir(parents=True, exist_ok=True)
    temporary = uploads_dir / f".{uuid4()}.part"
    digest = hashlib.sha256()
    size = 0
    kind: Kind | None = None
    try:
        with temporary.open("xb") as target:
            while block := source.read(READ_SIZE):
                if kind is None:
                    kind = detect_kind(filename, block)
                size += len(block)
                if size > max_bytes:
                    raise FileTooLargeError
                digest.update(block)
                target.write(block)
            if kind is None:
                raise EmptyFileError
            target.flush()
            os.fsync(target.fileno())
        saved = SavedFile(sha256=digest.hexdigest(), size_bytes=size, kind=kind)
        temporary.replace(document_path(uploads_dir, saved.sha256, kind))
        return saved
    finally:
        temporary.unlink(missing_ok=True)
