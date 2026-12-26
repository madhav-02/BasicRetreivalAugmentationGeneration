"""Keeps files in a private Cloudflare R2 bucket, through the same requests as Amazon S3.

The secret key itself is never sent. It signs each request, with what AWS calls Signature
Version 4: https://docs.aws.amazon.com/AmazonS3/latest/API/sig-v4-authenticating-requests.html
"""

import asyncio
import hashlib
import hmac
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO
from urllib.parse import quote

import httpx2
from starlette.responses import RedirectResponse, Response

from app.files import Disposition, FilesError, MissingFileError, content_disposition

logger = logging.getLogger(__name__)

ALGORITHM = "AWS4-HMAC-SHA256"
NOTHING = hashlib.sha256(b"").hexdigest()

TIMEOUT = httpx2.Timeout(60, connect=5)
ATTEMPTS = 3
PIECE = 1024 * 1024
# Just long enough for the browser to follow it: whoever has the link can open the file.
LINK_SECONDS = 60

# For whoever uses the app. What to do about it is in the logs.
OUT_OF_REACH = "The file storage can't be reached. Try again in a minute."
REFUSED = "The file storage isn't working right now. Try again later."


@dataclass(frozen=True)
class Signer:
    key_id: str
    secret: str = field(repr=False)
    region: str = "auto"

    def _signature(
        self,
        time: str,
        method: str,
        path: str,
        query: str,
        headers: Mapping[str, str],
        contents: str,
    ) -> str:
        """`headers` in lower case and in order, `contents` as a fingerprint."""
        lines = [f"{name}:{value}" for name, value in headers.items()]
        request = "\n".join([method, path, query, *lines, "", ";".join(headers), contents])
        fingerprint = hashlib.sha256(request.encode()).hexdigest()
        text = "\n".join([ALGORITHM, time, self._scope(time), fingerprint])
        key = f"AWS4{self.secret}".encode()
        for part in (*self._scope(time).split("/"), text):
            key = hmac.digest(key, part.encode(), "sha256")
        return key.hex()

    def _scope(self, time: str) -> str:
        return f"{time[:8]}/{self.region}/s3/aws4_request"

    def headers(
        self,
        method: str,
        host: str,
        path: str,
        contents: str = NOTHING,
        *,
        extra: Mapping[str, str] | None = None,
        now: datetime | None = None,
    ) -> dict[str, str]:
        """What to send along with a request, so that it is accepted."""
        time = _time(now)
        signed = {"host": host, "x-amz-content-sha256": contents, "x-amz-date": time}
        signed = dict(sorted((signed | dict(extra or {})).items()))
        signature = self._signature(time, method, path, "", signed, contents)
        credential = f"{self.key_id}/{self._scope(time)}"
        signed["authorization"] = (
            f"{ALGORITHM} Credential={credential},"
            f"SignedHeaders={';'.join(n for n in signed)},Signature={signature}"
        )
        return signed

    def link(
        self,
        host: str,
        path: str,
        seconds: int,
        *,
        extra: Mapping[str, str] | None = None,
        now: datetime | None = None,
    ) -> str:
        """An address that opens one file, for anyone, until the time is up."""
        time = _time(now)
        parameters = {
            "X-Amz-Algorithm": ALGORITHM,
            "X-Amz-Credential": f"{self.key_id}/{self._scope(time)}",
            "X-Amz-Date": time,
            "X-Amz-Expires": str(seconds),
            "X-Amz-SignedHeaders": "host",
            **(extra or {}),
        }
        query = "&".join(f"{quote(k, '')}={quote(v, '')}" for k, v in sorted(parameters.items()))
        signature = self._signature(time, "GET", path, query, {"host": host}, "UNSIGNED-PAYLOAD")
        return f"https://{host}{path}?{query}&X-Amz-Signature={signature}"


def _time(now: datetime | None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")


class R2Files:
    def __init__(
        self,
        account_id: str,
        bucket: str,
        signer: Signer,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._host = f"{account_id}.r2.cloudflarestorage.com"
        self._bucket = bucket
        self._signer = signer
        self._transport = transport
        self._sleep = sleep

    async def save(self, name: str, source: BinaryIO) -> None:
        async with self._ask("PUT", name, source) as response:
            if response.status_code == 404:
                raise _refused(response)  # there is no such bucket

    async def exists(self, name: str) -> bool:
        async with self._ask("HEAD", name) as response:
            return response.status_code != 404

    async def delete(self, name: str) -> None:
        async with self._ask("DELETE", name):
            pass

    @asynccontextmanager
    async def open(self, name: str) -> AsyncIterator[Path]:
        """Downloads it, and deletes that copy afterwards."""
        with TemporaryDirectory() as folder:
            path = Path(folder) / name
            async with self._ask("GET", name) as response:
                if response.status_code == 404:
                    raise MissingFileError
                try:
                    with path.open("wb") as target:
                        async for piece in response.aiter_bytes(PIECE):
                            await asyncio.to_thread(target.write, piece)
                except httpx2.TransportError:
                    raise FilesError(OUT_OF_REACH) from None
            yield path

    def reply(
        self, name: str, *, filename: str, media_type: str, disposition: Disposition
    ) -> Response:
        """Sends the browser straight to R2, so the file doesn't pass through this server."""
        shown_as = {
            "response-content-disposition": content_disposition(disposition, filename),
            "response-content-type": media_type,
        }
        link = self._signer.link(self._host, self._path(name), LINK_SECONDS, extra=shown_as)
        return RedirectResponse(link, 303)

    def _path(self, name: str) -> str:
        return f"/{quote(self._bucket)}/{quote(name)}"

    @asynccontextmanager
    async def _ask(
        self, method: str, name: str, source: BinaryIO | None = None
    ) -> AsyncIterator[httpx2.Response]:
        """Its answer: that it worked, or 404. Anything else is an error."""
        async with httpx2.AsyncClient(timeout=TIMEOUT, transport=self._transport) as client:
            response = await self._answer(client, method, name, source)
            try:
                if not response.is_success and response.status_code != 404:
                    raise _refused(response)
                yield response
            finally:
                await response.aclose()

    async def _answer(
        self, client: httpx2.AsyncClient, method: str, name: str, source: BinaryIO | None
    ) -> httpx2.Response:
        """Every request can safely be sent again, because a name always has the same contents."""
        path = self._path(name)
        for attempt in range(1, ATTEMPTS + 1):
            # A file's name starts with its fingerprint, so damage on the way is noticed.
            contents = name.split(".")[0] if source else NOTHING
            headers = self._signer.headers(method, self._host, path, contents)
            if source:
                headers["content-length"] = str(source.seek(0, os.SEEK_END))
                source.seek(0)
            request = client.build_request(
                method,
                f"https://{self._host}{path}",
                headers=headers,
                content=_pieces(source) if source else None,
            )
            try:
                response = await client.send(request, stream=True)
            except httpx2.TransportError:
                pass  # never its own words, which could include the request
            else:
                if response.status_code < 500 and response.status_code != 429:
                    return response
                await response.aclose()
            if attempt < ATTEMPTS:
                await self._sleep(attempt)
        raise FilesError(OUT_OF_REACH)


def _refused(response: httpx2.Response) -> FilesError:
    logger.error(
        "R2 refused a request. Check the R2 settings",
        extra={"fields": {"status": response.status_code}},
    )
    return FilesError(REFUSED)


async def _pieces(source: BinaryIO) -> AsyncIterator[bytes]:
    while piece := await asyncio.to_thread(source.read, PIECE):
        yield piece
