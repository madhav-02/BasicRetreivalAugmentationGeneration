import asyncio
import hashlib
import io
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.files import FilesError, LocalFiles, MissingFileError
from app.r2 import ATTEMPTS, R2Files, Signer
from app.settings import get_settings
from app.storage import get_files
from tests.test_upload import stored_files, upload

CONTENTS = b"%PDF-1.7 zebras"
NAME = f"{hashlib.sha256(CONTENTS).hexdigest()}.pdf"
SECRET = "a-secret-key"  # noqa: S105


class FakeR2:
    """Keeps files like R2 does, after failing in the ways it is told to."""

    def __init__(self, *failures: int | Exception) -> None:
        self.failures = list(failures)
        self.stored: dict[str, bytes] = {}
        self.requests: list[httpx2.Request] = []
        self.waits: list[float] = []
        self.files = R2Files(
            "account",
            "bucket",
            Signer("key-id", SECRET),
            transport=httpx2.MockTransport(self.handle),
            sleep=self.sleep,
        )

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        contents = await request.aread()
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return httpx2.Response(failure, content=b"<Error>zebras</Error>")
        path = request.url.path
        if request.method == "PUT":
            assert request.headers["content-length"] == str(len(contents))
            assert request.headers["x-amz-content-sha256"] == hashlib.sha256(contents).hexdigest()
            self.stored[path] = contents
        elif request.method == "DELETE":
            self.stored.pop(path, None)
            return httpx2.Response(204)
        elif path not in self.stored:
            return httpx2.Response(404)
        return httpx2.Response(200, content=self.stored[path] if request.method == "GET" else b"")

    def save(self) -> None:
        asyncio.run(self.files.save(NAME, io.BytesIO(CONTENTS)))

    def read(self) -> bytes:
        async def run() -> tuple[Path, bytes]:
            async with self.files.open(NAME) as path:
                return path, path.read_bytes()

        path, contents = asyncio.run(run())
        assert path.name == NAME
        assert not path.exists()  # no copy stays behind
        return contents


def test_signatures_match_the_examples_in_amazons_documentation() -> None:
    signer = Signer("AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "us-east-1")
    host, now = "examplebucket.s3.amazonaws.com", datetime(2013, 5, 24, tzinfo=UTC)
    headers = signer.headers("GET", host, "/test.txt", extra={"range": "bytes=0-9"}, now=now)
    assert headers["authorization"].endswith(
        "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date,"
        "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    )
    assert signer.link(host, "/test.txt", 86400, now=now).endswith(
        "&X-Amz-Signature=aeeed9bbccd4d02ee5c0109b86d86835f995330da4c265957d157751f604d404"
    )


def test_a_file_is_saved_read_and_deleted() -> None:
    r2 = FakeR2()
    r2.save()
    assert r2.stored == {f"/bucket/{NAME}": CONTENTS}
    assert asyncio.run(r2.files.exists(NAME))
    assert r2.read() == CONTENTS
    asyncio.run(r2.files.delete(NAME))
    asyncio.run(r2.files.delete(NAME))
    assert not asyncio.run(r2.files.exists(NAME))
    with pytest.raises(MissingFileError):
        r2.read()
    for request in r2.requests:
        assert request.url.host == "account.r2.cloudflarestorage.com"
        assert not request.url.query  # addresses are logged, so nothing private is in them
        assert SECRET not in str(request.headers)


def test_the_whole_file_is_sent_again_after_a_failure() -> None:
    r2 = FakeR2(503, httpx2.ConnectError("zebras"))
    r2.save()
    assert r2.stored == {f"/bucket/{NAME}": CONTENTS}
    assert len(r2.waits) == 2


@pytest.mark.parametrize(
    ("failures", "message", "requests"),
    [
        ([500] * ATTEMPTS, "can't be reached", ATTEMPTS),
        ([httpx2.ReadTimeout(SECRET)] * ATTEMPTS, "can't be reached", ATTEMPTS),
        ([403], "Check the R2 settings", 1),
        ([404], "Check the R2 settings", 1),
    ],
)
def test_failures_are_explained_and_give_nothing_away(
    failures: list[int | Exception], message: str, requests: int
) -> None:
    r2 = FakeR2(*failures)
    with pytest.raises(FilesError, match=message) as error:
        r2.save()
    assert len(r2.requests) == requests
    assert SECRET not in str(error.value)
    assert "zebras" not in str(error.value)


def test_browsers_get_a_short_link_that_says_how_to_show_the_file() -> None:
    reply = FakeR2().files.reply(
        NAME, filename='rés"umé.pdf', media_type="application/pdf", disposition="inline"
    )
    assert reply.status_code == 303
    link = urlsplit(reply.headers["location"])
    assert (link.scheme, link.path) == ("https", f"/bucket/{NAME}")
    query = parse_qs(link.query)
    assert query["X-Amz-Expires"] == ["60"]
    assert query["response-content-type"] == ["application/pdf"]
    assert query["response-content-disposition"] == [
        "inline; filename*=UTF-8''r%C3%A9s%22um%C3%A9.pdf"
    ]


def test_the_app_works_with_files_in_r2(
    client: TestClient, uploads_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r2 = FakeR2()
    monkeypatch.setattr("app.routes.documents.get_files", lambda: r2.files)
    pdf = Path(__file__).with_name("fixtures") / "handbook.pdf"
    book = upload(client, pdf.read_bytes(), "handbook.pdf").json()["id"]
    notes = upload(client, b"# Notes", "notes.md").json()["id"]
    assert len(r2.stored) == 2
    assert stored_files(uploads_dir) == []

    opened = client.get(f"/documents/{book}/file", follow_redirects=False)
    assert opened.status_code == 303
    assert opened.headers["location"].startswith("https://account.r2.cloudflarestorage.com/")
    # Read by our own page, which may not fetch from anywhere else.
    shown = client.get(f"/documents/{notes}/file", follow_redirects=False)
    assert (shown.status_code, shown.content) == (200, b"# Notes")
    assert client.get(f"/documents/{book}/pages/1").headers["content-type"] == "image/png"

    r2.failures = [503] * ATTEMPTS
    failed = client.get(f"/documents/{book}/pages/1")
    assert (failed.status_code, "can't be reached" in failed.json()["detail"]) == (503, True)

    for document in (book, notes):
        assert client.delete(f"/documents/{document}").status_code == 204
    assert r2.stored == {}


def test_r2_is_used_once_all_of_it_is_set_up(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    assert isinstance(get_files(), LocalFiles)
    monkeypatch.setattr(settings, "r2_bucket", "bucket")
    assert isinstance(get_files(), LocalFiles)  # that one isn't a secret, and has a usual value
    monkeypatch.setattr(settings, "r2_account_id", "account")
    monkeypatch.setattr(settings, "r2_access_key_id", "key-id")
    with pytest.raises(FilesError, match="partly set up"):
        get_files()
    monkeypatch.setattr(settings, "r2_secret_access_key", SecretStr(SECRET))
    assert isinstance(get_files(), R2Files)
