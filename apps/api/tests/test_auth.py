import re
from collections.abc import Iterator
from dataclasses import replace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app import email_links, emails
from app.main import app
from app.rate_limits import SIGN_UP
from app.routes import auth
from app.settings import get_settings

PASSWORD = "correct horse battery"  # noqa: S105
SAM = {"username": "sam", "email": "sam@example.com", "password": PASSWORD}


def sql(statement: str) -> list[object]:
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        result = connection.execute(text(statement))
        rows = list(result.scalars()) if result.returns_rows else []
    engine.dispose()
    return rows


@pytest.fixture
def visitor(database: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A browser nobody has logged in with."""

    async def accept(password: str) -> None:
        """Doesn't ask Have I Been Pwned."""

    monkeypatch.setattr(auth, "check_new_password", accept)
    with TestClient(app) as client:
        yield client
    sql("DELETE FROM users WHERE username = 'sam'")
    sql("DELETE FROM rate_limits")


@pytest.fixture(autouse=True)
def inbox(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """What was sent, as addresses and texts. Emails are sent right away, without the queue."""
    received: list[tuple[str, str]] = []

    async def deliver(to: str, subject: str, body: str) -> None:
        received.append((to, body))

    async def send_now(user_id: UUID | None, purpose: email_links.Purpose) -> None:
        if user_id is not None:
            await email_links.send_link(app.state.engine, user_id, purpose)

    monkeypatch.setattr(emails, "send", deliver)
    monkeypatch.setattr(auth, "queue_email_link", send_now)
    return received


def code_in(email: tuple[str, str]) -> str:
    [code] = re.findall(r"#(\S+)", email[1])
    return str(code)


def test_signing_up_logs_you_in_until_you_log_out(visitor: TestClient) -> None:
    assert visitor.get("/auth/me").status_code == 401

    response = visitor.post("/auth/signup", json=SAM | {"username": " sam "})
    assert response.status_code == 201
    assert response.json().keys() == {"id", "name", "email", "email_confirmed"}
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert visitor.get("/auth/me").json()["name"] == "sam"

    code = visitor.cookies["session"]
    assert visitor.post("/auth/logout").status_code == 204
    assert "session" not in visitor.cookies
    # Not only forgotten by the browser: a copy of the code no longer works either.
    assert visitor.get("/auth/me", headers={"cookie": f"session={code}"}).status_code == 401


def test_logging_in_needs_the_right_password(visitor: TestClient) -> None:
    visitor.post("/auth/signup", json=SAM)
    visitor.post("/auth/logout")

    wrong = visitor.post("/auth/login", json=SAM | {"password": "not the password"})
    unknown = visitor.post("/auth/login", json=SAM | {"username": "nobody"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert visitor.get("/auth/me").status_code == 401

    assert visitor.post("/auth/login", json=SAM | {"username": "SAM"}).status_code == 200
    assert visitor.get("/auth/me").status_code == 200


def test_a_username_can_be_taken_only_once(visitor: TestClient) -> None:
    visitor.post("/auth/signup", json=SAM)
    again = visitor.post("/auth/signup", json=SAM | {"username": "SAM"})
    assert again.status_code == 409


@pytest.mark.parametrize(
    "wrong",
    [
        {"username": "me"},
        {"username": "sam!"},
        {"email": "sam"},
        {"email": "a b@example.com"},
        {"email": "a,b@example.com"},
    ],
)
def test_bad_details_are_refused_without_repeating_the_password(
    visitor: TestClient, wrong: dict[str, str]
) -> None:
    response = visitor.post("/auth/signup", json=SAM | wrong)
    assert response.status_code == 422
    assert PASSWORD not in response.text


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE sessions SET expires_at = now()",
        "UPDATE sessions SET last_used_at = now() - interval '8 days'",
        "UPDATE users SET disabled_at = now()",
    ],
)
def test_logins_end(visitor: TestClient, change: str) -> None:
    visitor.post("/auth/signup", json=SAM)
    assert visitor.get("/auth/me").status_code == 200
    sql(change)
    assert visitor.get("/auth/me").status_code == 401


def test_neither_the_code_nor_the_password_is_stored(visitor: TestClient) -> None:
    visitor.post("/auth/signup", json=SAM)
    code = visitor.cookies["session"]
    [stored] = sql(
        "SELECT s::text || c::text FROM sessions s JOIN password_credentials c USING (user_id)"
    )
    assert code not in str(stored)
    assert PASSWORD not in str(stored)


def test_over_https_the_cookie_is_locked_to_this_site(
    visitor: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "cookie_secure", True)
    cookie = visitor.post("/auth/signup", json=SAM).headers["set-cookie"]
    assert cookie.startswith("__Host-session=")
    assert "Secure" in cookie
    assert "Path=/" in cookie
    assert "Domain" not in cookie


def test_everything_else_needs_a_login(visitor: TestClient) -> None:
    open_to_all = {
        "/health",
        "/auth/signup",
        "/auth/login",
        "/auth/logout",
        "/auth/email/confirm",
        "/auth/password/forgot",
        "/auth/password/reset",
        "/auth/options",
        "/auth/google",
        "/auth/google/callback",
    }
    tried = 0
    for path, methods in app.openapi()["paths"].items():
        if path in open_to_all:
            continue
        address = re.sub(r"\{\w+\}", "1", path)
        for method in methods:
            response = visitor.request(method, address, json={"question": "Hello?"})
            assert response.status_code == 401, f"{method} {path}"
            tried += 1
    assert tried > 10


def test_an_email_is_confirmed_with_a_link_that_works_once(
    visitor: TestClient, inbox: list[tuple[str, str]]
) -> None:
    visitor.post("/auth/signup", json=SAM)
    [email] = inbox
    assert email[0] == "sam@example.com"
    code = code_in(email)
    assert visitor.get("/auth/me").json()["email_confirmed"] is False

    assert visitor.post("/auth/password/reset", json=SAM | {"code": code}).status_code == 400
    assert visitor.post("/auth/email/confirm", json={"code": code}).status_code == 204
    assert visitor.get("/auth/me").json()["email_confirmed"] is True
    assert visitor.post("/auth/email/confirm", json={"code": code}).status_code == 400


def test_a_forgotten_password_is_replaced_and_ends_every_login(
    visitor: TestClient, inbox: list[tuple[str, str]]
) -> None:
    visitor.post("/auth/signup", json=SAM)
    sql("UPDATE users SET email_verified_at = now() WHERE username = 'sam'")
    assert visitor.post("/auth/password/forgot", json={"username": "Sam"}).status_code == 202
    code = code_in(inbox[-1])

    new = "a different long password"
    reset = {"code": code, "password": new}
    assert visitor.post("/auth/password/reset", json=reset).status_code == 204
    assert visitor.get("/auth/me").status_code == 401
    assert visitor.post("/auth/login", json=SAM).status_code == 401
    assert visitor.post("/auth/login", json=SAM | {"password": new}).status_code == 200
    assert visitor.post("/auth/password/reset", json=reset).status_code == 400


def test_no_reset_goes_to_an_unconfirmed_address(
    visitor: TestClient, inbox: list[tuple[str, str]]
) -> None:
    visitor.post("/auth/signup", json=SAM)
    inbox.clear()
    known = visitor.post("/auth/password/forgot", json={"username": "sam"})
    unknown = visitor.post("/auth/password/forgot", json={"username": "nobody"})
    assert (known.status_code, known.text) == (unknown.status_code, unknown.text)
    assert inbox == []


def test_only_the_newest_link_works_and_there_are_few_an_hour(
    visitor: TestClient, inbox: list[tuple[str, str]]
) -> None:
    visitor.post("/auth/signup", json=SAM)
    for _ in range(5):
        assert visitor.post("/auth/email/send").status_code == 202
    assert len(inbox) == email_links.MOST_PER_HOUR
    old, new = code_in(inbox[0]), code_in(inbox[-1])
    assert visitor.post("/auth/email/confirm", json={"code": old}).status_code == 400
    assert visitor.post("/auth/email/confirm", json={"code": new}).status_code == 204


def test_links_expire(visitor: TestClient, inbox: list[tuple[str, str]]) -> None:
    visitor.post("/auth/signup", json=SAM)
    sql("UPDATE auth_tokens SET expires_at = now()")
    response = visitor.post("/auth/email/confirm", json={"code": code_in(inbox[0])})
    assert response.status_code == 400


def test_nothing_opens_before_the_email_is_confirmed(
    visitor: TestClient, inbox: list[tuple[str, str]]
) -> None:
    visitor.post("/auth/signup", json=SAM)
    assert visitor.get("/documents").status_code == 403
    visitor.post("/auth/email/confirm", json={"code": code_in(inbox[0])})
    assert visitor.get("/documents").status_code == 200


def test_a_mistyped_address_can_be_corrected_until_it_is_confirmed(
    visitor: TestClient, inbox: list[tuple[str, str]]
) -> None:
    visitor.post("/auth/signup", json=SAM | {"email": "sma@example.com"})
    assert visitor.put("/auth/email", json={"email": "sam"}).status_code == 422
    assert visitor.put("/auth/email", json={"email": "sam@example.com"}).status_code == 202
    [wrong, right] = inbox
    assert right[0] == "sam@example.com"

    assert visitor.post("/auth/email/confirm", json={"code": code_in(wrong)}).status_code == 400
    assert visitor.post("/auth/email/confirm", json={"code": code_in(right)}).status_code == 204
    assert visitor.put("/auth/email", json={"email": "new@example.com"}).status_code == 409


def test_correcting_the_address_ends_old_links_even_when_no_more_are_sent(
    visitor: TestClient, inbox: list[tuple[str, str]]
) -> None:
    visitor.post("/auth/signup", json=SAM | {"email": "sma@example.com"})
    for _ in range(email_links.MOST_PER_HOUR):
        visitor.post("/auth/email/send")
    visitor.put("/auth/email", json={"email": "sam@example.com"})
    response = visitor.post("/auth/email/confirm", json={"code": code_in(inbox[-1])})
    assert response.status_code == 400


def guess(browser: TestClient, times: int, address: str, **who: str) -> list[int]:
    return [
        browser.post(
            "/auth/login",
            json=SAM | {"password": "a wrong guess"} | who,
            headers={"x-client-address": address},
        ).status_code
        for _ in range(times)
    ]


def test_guessing_a_password_is_stopped_only_for_the_one_guessing(visitor: TestClient) -> None:
    visitor.post("/auth/signup", json=SAM)
    assert guess(visitor, 6, "203.0.113.1") == [401] * 5 + [429]
    # Now even the right password is refused there, or guessing on would still pay off.
    stopped = visitor.post("/auth/login", json=SAM, headers={"x-client-address": "203.0.113.1"})
    assert stopped.status_code == 429
    assert stopped.json()["detail"] == "Too many attempts. Try again in 15 minutes."
    assert 0 < int(stopped.headers["retry-after"]) <= 900

    owner = {"x-client-address": "203.0.113.2"}
    assert visitor.post("/auth/login", json=SAM, headers=owner).status_code == 200
    # Usernames that don't exist are treated the same.
    assert guess(visitor, 6, "203.0.113.1", username="nobody") == [401] * 5 + [429]

    sql("UPDATE rate_limits SET ends_at = now()")
    assert guess(visitor, 1, "203.0.113.1") == [401]


def test_logging_in_forgets_earlier_mistakes(visitor: TestClient) -> None:
    visitor.post("/auth/signup", json=SAM)
    for _ in range(3):
        assert guess(visitor, 4, "203.0.113.1") == [401] * 4
        right = visitor.post("/auth/login", json=SAM, headers={"x-client-address": "203.0.113.1"})
        assert right.status_code == 200


def test_a_reset_password_works_right_after_too_many_guesses(
    visitor: TestClient, inbox: list[tuple[str, str]]
) -> None:
    visitor.post("/auth/signup", json=SAM)
    sql("UPDATE users SET email_verified_at = now() WHERE username = 'sam'")
    home = {"x-client-address": "203.0.113.1"}
    guess(visitor, 6, home["x-client-address"])
    visitor.post("/auth/password/forgot", json=SAM, headers=home)
    new = "a different long password"
    reset = {"code": code_in(inbox[-1]), "password": new}
    assert visitor.post("/auth/password/reset", json=reset, headers=home).status_code == 204
    login = visitor.post("/auth/login", json=SAM | {"password": new}, headers=home)
    assert login.status_code == 200


def test_one_address_cannot_make_accounts_in_bulk(
    visitor: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.routes.auth.SIGN_UP", replace(SIGN_UP, most=1))
    assert visitor.post("/auth/signup", json=SAM).status_code == 201
    assert visitor.post("/auth/signup", json=SAM).status_code == 429
