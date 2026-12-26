from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app import jobs
from app.settings import get_settings
from tests.test_answer import ScriptedModel
from tests.test_ask import Use, use
from tests.test_conversations import ask, clean, read
from tests.test_hybrid import QuestionEmbedder
from tests.test_search import EXPENSES, library
from tests.test_upload import PDF, queued_jobs, stored_files, upload

__all__ = ["clean", "library", "use"]  # fixtures, used by name


def set_status(document_id: str, status: str) -> None:
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE documents SET status = :status, error = 'Broken' WHERE id = :id"),
            {"status": status, "id": document_id},
        )
    engine.dispose()


def test_deleting_removes_the_file_so_it_can_be_uploaded_again(
    client: TestClient, uploads_dir: Path
) -> None:
    document_id = upload(client, PDF).json()["id"]
    assert client.delete(f"/documents/{document_id}").status_code == 204
    assert client.get("/documents").json() == []
    assert stored_files(uploads_dir) == []
    assert client.delete(f"/documents/{document_id}").status_code == 404
    assert upload(client, PDF).status_code == 201


@pytest.mark.usefixtures("library", "clean")
def test_deleted_content_is_never_found_again(
    client: TestClient, uploads_dir: Path, use: Use
) -> None:
    model = use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    saved = ask(client, "Taxis?")
    [handbook] = [d for d in client.get("/documents").json() if d["filename"] == "handbook.pdf"]
    assert client.delete(f"/documents/{handbook['id']}").status_code == 204

    ask(client, "Taxis?")
    assert "Taxis up to $45" in model.received[0][1].content
    assert "Taxis up to $45" not in model.received[1][1].content
    [citation] = read(client, saved["conversation_id"])["messages"][0]["citations"]
    assert (citation["filename"], citation["text"]) == ("handbook.pdf", "")


def test_a_failed_document_can_be_tried_again_once(client: TestClient, uploads_dir: Path) -> None:
    document_id = upload(client, PDF).json()["id"]
    assert client.post(f"/documents/{document_id}/retry").status_code == 409  # still queued
    set_status(document_id, "failed")
    response = client.post(f"/documents/{document_id}/retry")
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["error"]) == ("queued", None)
    assert client.post(f"/documents/{document_id}/retry").status_code == 409
    assert len(queued_jobs(document_id)) == 2


def test_a_retry_that_cannot_be_queued_stays_failed(
    client: TestClient, uploads_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_queue(*args: object, **kwargs: object) -> None:
        raise ConnectionError("queue unavailable")

    document_id = upload(client, PDF).json()["id"]
    set_status(document_id, "failed")
    monkeypatch.setattr(jobs.ingest, "configure", broken_queue)
    assert client.post(f"/documents/{document_id}/retry").status_code == 503
    [document] = client.get("/documents").json()
    assert document["status"] == "failed"


def test_retrying_a_missing_document(client: TestClient) -> None:
    assert client.post(f"/documents/{uuid4()}/retry").status_code == 404


@pytest.mark.usefixtures("library", "clean")
def test_someone_elses_document_does_not_exist_for_you(
    client: TestClient, stranger: TestClient, uploads_dir: Path, use: Use
) -> None:
    model = use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    [document, *_] = client.get("/documents").json()
    set_status(document["id"], "failed")

    assert stranger.get("/documents").json() == []
    url = f"/documents/{document['id']}"
    for response in (
        stranger.get(f"{url}/file"),
        stranger.get(f"{url}/pages/1"),
        stranger.post(f"{url}/retry"),
        stranger.delete(url),
    ):
        assert response.status_code == 404
    assert len(client.get("/documents").json()) == 3

    # Not even by asking about it by its id.
    body = {"question": "Taxis?", "document_ids": [document["id"]]}
    events = stranger.post("/ask", json=body).text
    assert "handbook" not in events
    assert model.received == []
    saved = ask(stranger, "Taxis?")
    trace = stranger.get(f"/conversations/messages/{saved['message_id']}/trace").json()
    assert trace["candidates"] == []


def test_two_people_can_have_the_same_file(
    client: TestClient, stranger: TestClient, uploads_dir: Path
) -> None:
    mine = upload(client, PDF, "mine.pdf")
    theirs = upload(stranger, PDF, "theirs.pdf")
    # Neither is told that the other has it.
    assert (mine.status_code, theirs.status_code) == (201, 201)
    assert [d["filename"] for d in stranger.get("/documents").json()] == ["theirs.pdf"]
    [stored] = stored_files(uploads_dir)

    assert client.delete(f"/documents/{mine.json()['id']}").status_code == 204
    assert stored_files(uploads_dir) == [stored]
    assert stranger.get(f"/documents/{theirs.json()['id']}/file").content == PDF
    assert stranger.delete(f"/documents/{theirs.json()['id']}").status_code == 204
    assert stored_files(uploads_dir) == []
