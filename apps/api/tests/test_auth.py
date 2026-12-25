import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import app
from app.routes import auth
from app.settings import get_settings

PASSWORD = "correct horse battery"  # noqa: S105
SAM = {"name": "Sam", "email": "sam@example.com", "password": PASSWORD}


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
    sql("DELETE FROM users WHERE email = 'sam@example.com'")


def test_signing_up_logs_you_in_until_you_log_out(visitor: TestClient) -> None:
    assert visitor.get("/auth/me").status_code == 401

    response = visitor.post("/auth/signup", json=SAM | {"email": " Sam@Example.com "})
    assert response.status_code == 201
    assert response.json().keys() == {"id", "name", "email"}
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert visitor.get("/auth/me").json()["email"] == "sam@example.com"

    code = visitor.cookies["session"]
    assert visitor.post("/auth/logout").status_code == 204
    assert "session" not in visitor.cookies
    # Not only forgotten by the browser: a copy of the code no longer works either.
    assert visitor.get("/auth/me", headers={"cookie": f"session={code}"}).status_code == 401


def test_logging_in_needs_the_right_password(visitor: TestClient) -> None:
    visitor.post("/auth/signup", json=SAM)
    visitor.post("/auth/logout")

    wrong = visitor.post("/auth/login", json=SAM | {"password": "not the password"})
    unknown = visitor.post("/auth/login", json=SAM | {"email": "nobody@example.com"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert visitor.get("/auth/me").status_code == 401

    assert visitor.post("/auth/login", json=SAM | {"email": "SAM@example.com"}).status_code == 200
    assert visitor.get("/auth/me").status_code == 200


def test_an_email_can_sign_up_only_once(visitor: TestClient) -> None:
    visitor.post("/auth/signup", json=SAM)
    again = visitor.post("/auth/signup", json=SAM | {"email": "SAM@example.com"})
    assert again.status_code == 409


@pytest.mark.parametrize("wrong", [{"name": " "}, {"email": "sam"}, {"email": "a b@example.com"}])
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
    open_to_all = {"/health", "/auth/signup", "/auth/login", "/auth/logout"}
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
