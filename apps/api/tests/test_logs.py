import asyncio
import json
import logging
from collections.abc import Iterator
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.generation.llm import ModelError
from app.jobs import job_app
from app.logs import JsonFormatter, readable, request_context
from app.main import app
from app.settings import get_settings
from tests.test_answer import ScriptedModel
from tests.test_ask import BrokenMidway, Use, use
from tests.test_conversations import clean
from tests.test_hybrid import QuestionEmbedder
from tests.test_ingest_job import FlakyEmbedder, embedder
from tests.test_search import EXPENSES, library

__all__ = ["clean", "embedder", "library", "use"]  # fixtures, used by name


@pytest.fixture
def written() -> Iterator[StringIO]:
    """Everything logged during the test, as it is written in the real app."""
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("test"))
    # The test client logs its own requests, which the real app doesn't make.
    handler.addFilter(lambda record: "http://testserver" not in record.getMessage())
    logging.getLogger().addHandler(handler)
    yield stream
    logging.getLogger().removeHandler(handler)


def lines(written: StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in written.getvalue().splitlines()]


def test_one_upload_can_be_followed_into_the_worker(
    uploads_dir: Path, embedder: FlakyEmbedder, written: StringIO
) -> None:
    embedder.failures = 1  # so it is also seen being tried again
    # Closed before the worker starts: they are separate programs, but share one queue here.
    with TestClient(app) as client:
        files = {"file": ("secret plans.md", b"# Zoo\n\nWe keep zebras.")}
        response = client.post("/documents", files=files)
    assert response.status_code == 201
    document_id, request_id = response.json()["id"], response.headers["x-request-id"]

    async def work() -> None:
        async with job_app.open_async():
            for _ in range(3):
                await job_app.run_worker_async(wait=False, install_signal_handlers=False)
                await asyncio.sleep(0.05)

    asyncio.run(work())
    followed = [e["message"] for e in lines(written) if e.get("request") == request_id]
    for expected in (
        f"Document {document_id} is queued for indexing",
        "POST /documents",
        f"Read document {document_id}",
        f"Document {document_id} could not be indexed",
        f"Document {document_id} is ready",
    ):
        assert expected in followed
    assert "secret plans" not in written.getvalue()
    assert "zebra" not in written.getvalue()


@pytest.mark.usefixtures("library", "clean")
def test_questions_answers_and_passages_are_not_logged(
    client: TestClient, use: Use, written: StringIO
) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    client.post("/ask", json={"question": "What about zebras?"})
    for error in (RuntimeError("zebras cost $45"), ModelError("Ollama said: zebras")):
        use(QuestionEmbedder(EXPENSES), BrokenMidway(error))
        client.post("/ask", json={"question": "What about zebras?"})
    text = written.getvalue()
    assert "RuntimeError" in text
    assert "ModelError" in text
    assert "answered" in text
    assert "zebra" not in text
    assert "$45" not in text


def test_request_ids_are_passed_on_only_if_they_look_like_one(client: TestClient) -> None:
    def id_for(given: str) -> str:
        return client.get("/health", headers={"x-request-id": given}).headers["x-request-id"]

    assert id_for("0123abcd-0123") == "0123abcd-0123"
    assert id_for("<script>") != "<script>"
    assert id_for("a" * 500) != "a" * 500


def test_refused_requests_and_only_failed_health_checks_are_logged(
    client: TestClient, written: StringIO
) -> None:
    client.get("/health")
    assert written.getvalue() == ""
    client.get("/documents?private=1", headers={"origin": "https://evil.example"})
    [line] = lines(written)
    assert (line["message"], line["status"]) == ("GET /documents", 403)


def test_an_error_is_logged_without_its_own_words() -> None:
    key = get_settings().postgres_password.get_secret_value()
    try:
        try:
            raise ValueError(f"password {key} and a page of text")
        except ValueError as error:
            raise RuntimeError("quoting the page of text") from error
    except RuntimeError as error:
        record = logging.LogRecord(
            "app.x", logging.ERROR, "x.py", 1, "It broke", None, (type(error), error, None)
        )
    line = JsonFormatter("api").format(record)
    entry = json.loads(line)
    assert (entry["message"], entry["error"]) == ("It broke", "RuntimeError from ValueError")
    assert "test_logs.py" in entry["at"][-1]
    assert "page of text" not in line


def test_messages_from_libraries_that_read_documents_are_left_out() -> None:
    record = logging.LogRecord(
        "docling.pipeline", logging.WARNING, "x.py", 7, "Odd text: %s", ("salary",), None
    )
    line = JsonFormatter("worker").format(record)
    assert "salary" not in line
    assert "docling.pipeline, line 7" in line


def test_readable_logs_follow_an_id_through_its_request() -> None:
    def line(name: str, second: int, request: str | None, **fields: object) -> str:
        record = logging.LogRecord("app.x", logging.INFO, "x.py", 1, name, None, None)
        record.created = second
        record.fields = fields
        if request is None:
            return JsonFormatter("api").format(record)
        with request_context(request):
            return JsonFormatter("api").format(record)

    written = [
        line("Document 42-abc is ready", 30, "aaaaaaaa"),
        "Loading weights: 100%",
        line("POST /documents", 10, "aaaaaaaa", status=201),
        line("GET /documents", 20, "bbbbbbbb"),
        line("Started", 1, None),
    ]
    assert len(list(readable(written))) == 4
    followed = list(readable(written, "42-abc"))
    assert ["POST /documents  status=201" in followed[0], "42-abc is ready" in followed[1]] == [
        True,
        True,
    ]
    assert len(followed) == 2
