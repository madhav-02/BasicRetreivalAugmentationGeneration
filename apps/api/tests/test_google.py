import base64
import json
import time
from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.test_auth import sql

SAM = {"sub": "123", "email": "sam@gmail.com", "email_verified": True, "name": "Sam Lee"}


class Google:
    """Stands in for Google. Says that `claims` logged in, whatever the code."""

    def __init__(self) -> None:
        self.claims: dict[str, object] = dict(SAM)
        self.sent: dict[str, list[str]] = {}

    def reply(self, request: httpx2.Request) -> httpx2.Response:
        self.sent = parse_qs(request.content.decode())
        payload = base64.urlsafe_b64encode(json.dumps(self.claims).encode()).decode().rstrip("=")
        return httpx2.Response(200, json={"id_token": f"header.{payload}.signature"})


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Google:
    fake = Google()
    real = httpx2.AsyncClient
    transport = httpx2.MockTransport(fake.reply)
    monkeypatch.setattr(
        httpx2, "AsyncClient", lambda **options: real(transport=transport, **options)
    )
    return fake


@pytest.fixture
def browser(database: None) -> Iterator[TestClient]:
    with TestClient(app, follow_redirects=False) as client:
        yield client
    sql("DELETE FROM users WHERE email ILIKE 'sam@%'")


def log_in(browser: TestClient, google: Google, **claims: object) -> str:
    """Goes to Google and comes back. Returns where it ends up."""
    start = browser.get("/auth/google")
    asked = {k: v[0] for k, v in parse_qs(urlsplit(start.headers["location"]).query).items()}
    google.claims = (
        SAM
        | {
            "iss": "https://accounts.google.com",
            "aud": asked["client_id"],
            "exp": int(time.time()) + 3600,
            "nonce": asked["nonce"],
        }
        | claims
    )
    back = browser.get("/auth/google/callback", params={"code": "c", "state": asked["state"]})
    assert back.status_code == 303
    return back.headers["location"]


def test_the_first_visit_makes_an_account_and_later_ones_find_it(
    browser: TestClient, google: Google
) -> None:
    assert log_in(browser, google) == "/"
    assert google.sent["code_verifier"][0]
    me = browser.get("/auth/me").json()
    assert (me["name"], me["email"], me["email_confirmed"]) == ("Sam Lee", "sam@gmail.com", True)
    assert browser.get("/documents").status_code == 200

    browser.post("/auth/logout")
    # A new address at Google is still the same person.
    assert log_in(browser, google, email="sam@example.com") == "/"
    assert browser.get("/auth/me").json()["id"] == me["id"]


@pytest.mark.parametrize(
    ("email", "confirmed", "same_account"),
    [
        ("sam@gmail.com", True, True),
        ("sam@gmail.com", False, False),  # anyone could have signed up with this address
        ("sam@example.com", True, False),  # Google doesn't run this mailbox
    ],
)
def test_a_password_account_is_joined_only_if_the_address_is_proven(
    browser: TestClient, google: Google, email: str, confirmed: bool, same_account: bool
) -> None:
    when = "now()" if confirmed else "NULL"
    [existing] = sql(
        "INSERT INTO users (username, name, email, email_verified_at)"  # noqa: S608
        f" VALUES ('sam', 'sam', '{email}', {when}) RETURNING id::text"
    )
    assert log_in(browser, google, email=email) == "/"
    assert (browser.get("/auth/me").json()["id"] == existing) is same_account


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "another-app"},
        {"iss": "https://evil.example"},
        {"exp": 1},
        {"nonce": "another-login"},
        {"email_verified": False},
        {"sub": None},
    ],
)
def test_a_token_that_cannot_be_trusted_is_refused(
    browser: TestClient, google: Google, claims: dict[str, object]
) -> None:
    assert log_in(browser, google, **claims) == "/login?problem=google"
    assert browser.get("/auth/me").status_code == 401


def test_coming_back_without_having_left_is_refused(browser: TestClient, google: Google) -> None:
    planted = {"code": "c", "state": "s"}
    response = browser.get("/auth/google/callback", params=planted)
    assert response.headers["location"] == "/login?problem=google"
    browser.get("/auth/google")
    response = browser.get("/auth/google/callback", params=planted)
    assert response.headers["location"] == "/login?problem=google"
    assert google.sent == {}


def test_a_disabled_account_stays_closed(browser: TestClient, google: Google) -> None:
    log_in(browser, google)
    sql("UPDATE users SET disabled_at = now() WHERE email = 'sam@gmail.com'")
    assert log_in(browser, google) == "/login?problem=disabled"
    assert browser.get("/auth/me").status_code == 401
