"""Keeps uploaded files, each named by a fingerprint of its contents.

LocalFiles keeps them in a folder, which is only meant for developing. See app/r2.py for the
one that others can rely on, and app/storage.py for which is used.
"""

import asyncio
import os
import shutil
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import BinaryIO, Literal, Protocol
from urllib.parse import quote
from uuid import uuid4

from starlette.responses import FileResponse, Response

Disposition = Literal["inline", "attachment"]


class FilesError(Exception):
    """The files can't be reached. The message is for the user and never contains secrets."""


class MissingFileError(Exception):
    pass


class Files(Protocol):
    async def save(self, name: str, source: BinaryIO) -> None:
        """A half-written file never appears under its name."""

    async def exists(self, name: str) -> bool: ...

    async def delete(self, name: str) -> None:
        """Does nothing if there is no such file."""

    def open(self, name: str) -> AbstractAsyncContextManager[Path]:
        """Where to read it on this computer, until the end of the `async with`."""

    def reply(
        self, name: str, *, filename: str, media_type: str, disposition: Disposition
    ) -> Response:
        """Gives the file to the browser, under the name it was uploaded with."""


def content_disposition(disposition: Disposition, filename: str) -> str:
    return f"{disposition}; filename*=UTF-8''{quote(filename, '')}"


def file_name(sha256: str, kind: str) -> str:
    return f"{sha256}.{kind}"


class LocalFiles:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    async def save(self, name: str, source: BinaryIO) -> None:
        await asyncio.to_thread(self._save, name, source)

    def _save(self, name: str, source: BinaryIO) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        temporary = self._folder / f".{uuid4()}.part"
        try:
            with temporary.open("xb") as target:
                source.seek(0)
                shutil.copyfileobj(source, target)
                target.flush()
                os.fsync(target.fileno())
            temporary.replace(self._folder / name)
        finally:
            temporary.unlink(missing_ok=True)

    async def exists(self, name: str) -> bool:
        return await asyncio.to_thread((self._folder / name).is_file)

    async def delete(self, name: str) -> None:
        await asyncio.to_thread((self._folder / name).unlink, missing_ok=True)

    @asynccontextmanager
    async def open(self, name: str) -> AsyncIterator[Path]:
        if not await self.exists(name):
            raise MissingFileError
        yield self._folder / name

    def reply(
        self, name: str, *, filename: str, media_type: str, disposition: Disposition
    ) -> Response:
        return FileResponse(
            self._folder / name,
            media_type=media_type,
            filename=filename,
            content_disposition_type=disposition,
        )
