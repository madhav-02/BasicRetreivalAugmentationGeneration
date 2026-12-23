import pytest
from fastapi.testclient import TestClient

from app.main import app

PDF_FORM = {"file": ("x.pdf", b"%PDF-1.7\nx", "application/pdf")}


@pytest.fixture
def api() -> TestClient:
    """A client that checks only the guard: no lifespan, so no database is needed."""
    return TestClient(app, base_url="http://127.0.0.1:8000")


def test_server_side_calls_from_the_web_app_pass(api: TestClient) -> None:
    # The web app's server sends no Origin or Sec-Fetch-Site headers.
    response = api.get("/openapi.json", headers={"host": "api:8000"})
    assert response.status_code == 200


def test_opening_the_api_yourself_in_a_browser_passes(api: TestClient) -> None:
    response = api.get("/docs", headers={"sec-fetch-site": "none"})
    assert response.status_code == 200


def test_the_api_docs_page_can_call_the_api(api: TestClient) -> None:
    headers = {"origin": "http://127.0.0.1:8000", "sec-fetch-site": "same-origin"}
    assert api.get("/openapi.json", headers=headers).status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "https://evil.example"},
        {"origin": "http://localhost:3000"},  # even the web app's page: it must go via its server
        {"origin": "null"},  # sandboxed frames and local files
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-site"},
    ],
)
def test_uploads_from_other_websites_are_refused(api: TestClient, headers: dict[str, str]) -> None:
    response = api.post("/documents", files=PDF_FORM, headers=headers)
    assert response.status_code == 403
    assert response.text == "Cross-site request"


def test_questions_from_other_websites_are_refused(api: TestClient) -> None:
    response = api.post(
        "/ask",
        json={"question": "What's in your files?"},
        headers={"origin": "https://evil.example"},
    )
    assert response.status_code == 403


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "127.0.0.1.evil.example"])
def test_unknown_host_names_are_refused(api: TestClient, host: str) -> None:
    # What a page sends after pointing its own name at 127.0.0.1 (DNS rebinding).
    response = api.get("/documents", headers={"host": host})
    assert response.status_code == 400
    assert response.text == "Unknown host"


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000", "LOCALHOST", "[::1]:8000"])
def test_local_host_names_pass(api: TestClient, host: str) -> None:
    assert api.get("/openapi.json", headers={"host": host}).status_code == 200
