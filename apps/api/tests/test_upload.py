import hashlib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import create_engine, text

from app import jobs
from app.routes.documents import display_name
from app.settings import get_settings

PDF = b"%PDF-1.7\nhello"


def upload(client: TestClient, content: bytes, filename: str = "guide.pdf") -> Response:
    return client.post("/documents", files={"file": (filename, content, "application/pdf")})


def stored_files(uploads_dir: Path) -> list[str]:
    return sorted(p.name for p in uploads_dir.glob("*")) if uploads_dir.exists() else []


def test_pdf_is_saved_and_queued(client: TestClient, uploads_dir: Path) -> None:
    response = upload(client, PDF)
    assert response.status_code == 201
    body = response.json()
    assert (body["filename"], body["size_bytes"], body["status"]) == (
        "guide.pdf",
        len(PDF),
        "queued",
    )
    saved = uploads_dir / f"{hashlib.sha256(PDF).hexdigest()}.pdf"
    assert saved.read_bytes() == PDF
    assert stored_files(uploads_dir) == [saved.name]
    assert queued_jobs(body["id"]) == [("ingest_document", body["id"], "todo")]


def queued_jobs(document_id: str) -> list[tuple[str, str, str]]:
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT task_name, lock, status FROM jobs.procrastinate_jobs"
                " WHERE args->>'document_id' = :id"
            ),
            {"id": document_id},
        )
        result = [(r.task_name, r.lock, str(r.status)) for r in rows]
    engine.dispose()
    return result


def test_upload_is_undone_if_indexing_cannot_be_queued(
    client: TestClient, uploads_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_queue(*args: object, **kwargs: object) -> None:
        raise ConnectionError("queue unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(jobs.ingest, "configure", broken_queue)
        response = upload(client, PDF)
    assert response.status_code == 503
    assert "Try again" in response.json()["detail"]
    assert stored_files(uploads_dir) == []

    # Not refused as a duplicate of the upload that failed.
    assert upload(client, PDF).status_code == 201


def test_same_contents_under_another_name_is_a_duplicate(
    client: TestClient, uploads_dir: Path
) -> None:
    assert upload(client, PDF, "first.pdf").status_code == 201
    response = upload(client, PDF, "second.pdf")
    assert response.status_code == 409
    assert "first.pdf" in response.json()["detail"]
    assert len(stored_files(uploads_dir)) == 1


def test_simultaneous_duplicates_store_one_document(client: TestClient, uploads_dir: Path) -> None:
    with ThreadPoolExecutor(5) as pool:
        codes = sorted(pool.map(lambda _: upload(client, PDF).status_code, range(5)))
    assert codes == [201, 409, 409, 409, 409]
    assert len(stored_files(uploads_dir)) == 1


@pytest.mark.parametrize(
    ("content", "expected"),
    [(b"", 400), (b"just text", 415), (b"PK\x03\x04 a Word file", 415)],
)
def test_unusable_files_are_rejected(
    client: TestClient, uploads_dir: Path, content: bytes, expected: int
) -> None:
    assert upload(client, content).status_code == expected
    assert stored_files(uploads_dir) == []


@pytest.mark.parametrize(
    ("filename", "content", "kind"),
    [
        ("Notes.MD", b"# Notes about %PDF- files", "md"),
        ("notes.markdown", b"# Notes", "md"),
        ("notes.txt", "Größe".encode("utf-16"), "txt"),
        ("report.docx", b"PK\x03\x04...", "docx"),
    ],
)
def test_other_kinds_are_saved_as_what_they_are(
    client: TestClient, uploads_dir: Path, filename: str, content: bytes, kind: str
) -> None:
    response = upload(client, content, filename)
    assert response.status_code == 201
    assert stored_files(uploads_dir) == [f"{hashlib.sha256(content).hexdigest()}.{kind}"]
    file = client.get(f"/documents/{response.json()['id']}/file")
    assert file.content == content
    assert file.headers["content-disposition"].startswith(
        "attachment" if kind == "docx" else "inline"
    )
    assert client.delete(f"/documents/{response.json()['id']}").status_code == 204
    assert stored_files(uploads_dir) == []


@pytest.mark.parametrize("filename", ["photo.txt", "photo.md", "photo.docx", "photo.png"])
def test_a_name_that_does_not_match_the_contents_is_refused(
    client: TestClient, uploads_dir: Path, filename: str
) -> None:
    response = upload(client, b"\x89PNG\r\n\x00\x00", filename)
    assert response.status_code == 415
    assert "Word" in response.json()["detail"]


def test_a_duplicate_of_another_kind_leaves_no_file_behind(
    client: TestClient, uploads_dir: Path
) -> None:
    assert upload(client, b"# Notes", "notes.md").status_code == 201
    [stored] = stored_files(uploads_dir)
    assert upload(client, b"# Notes", "notes.txt").status_code == 409
    assert stored_files(uploads_dir) == [stored]


def test_size_limit_is_exact(
    client: TestClient, uploads_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    limit = 1024 * 1024
    assert upload(client, PDF.ljust(limit, b" ")).status_code == 201
    assert upload(client, PDF.ljust(limit + 1, b" ")).status_code == 413
    assert len(stored_files(uploads_dir)) == 1


def test_huge_upload_is_refused_before_it_is_read(client: TestClient, uploads_dir: Path) -> None:
    headers = {"content-length": str(10**12), "content-type": "multipart/form-data; boundary=x"}
    assert client.post("/documents", headers=headers, content=b"").status_code == 413


def test_upload_without_a_size_is_refused(client: TestClient, uploads_dir: Path) -> None:
    def body() -> Iterator[bytes]:
        yield b"--x--"

    headers = {"content-type": "multipart/form-data; boundary=x"}
    assert client.post("/documents", headers=headers, content=body()).status_code == 411


def test_missing_file_is_rejected(client: TestClient, uploads_dir: Path) -> None:
    assert client.post("/documents", data={"file": "not a file"}).status_code == 400


@pytest.mark.parametrize(
    ("given", "shown"),
    [
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\Users\\me\\report.pdf", "report.pdf"),
        ("bad\x00\nname.pdf", "badname.pdf"),
        ("résumé 2026.pdf", "résumé 2026.pdf"),
        ("", "Untitled"),
        (None, "Untitled"),
    ],
)
def test_display_name(given: str | None, shown: str) -> None:
    assert display_name(given) == shown


def test_documents_are_listed_newest_first_with_status(
    client: TestClient, uploads_dir: Path
) -> None:
    assert client.get("/documents").json() == []
    first = upload(client, PDF, "first.pdf").json()
    second = upload(client, PDF + b" v2", "second.pdf").json()

    listed = client.get("/documents").json()
    assert [d["filename"] for d in listed] == ["second.pdf", "first.pdf"]
    assert [d["id"] for d in listed] == [second["id"], first["id"]]
    assert all(d["status"] == "queued" for d in listed)
    assert set(listed[0]) == {
        "id",
        "filename",
        "kind",
        "size_bytes",
        "status",
        "error",
        "page_count",
        "created_at",
    }
