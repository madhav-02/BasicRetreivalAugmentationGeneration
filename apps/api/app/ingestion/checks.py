"""Checks uploaded files, and takes a fingerprint of their contents."""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal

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
class CheckedFile:
    sha256: str
    size_bytes: int
    kind: Kind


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


def check_file(source: BinaryIO, filename: str, max_bytes: int) -> CheckedFile:
    """Reads a file through once, refusing one that can't be used. `filename` only tells what
    kind it is."""
    digest = hashlib.sha256()
    size = 0
    kind: Kind | None = None
    while block := source.read(READ_SIZE):
        if kind is None:
            kind = detect_kind(filename, block)
        size += len(block)
        if size > max_bytes:
            raise FileTooLargeError
        digest.update(block)
    if kind is None:
        raise EmptyFileError
    return CheckedFile(sha256=digest.hexdigest(), size_bytes=size, kind=kind)
