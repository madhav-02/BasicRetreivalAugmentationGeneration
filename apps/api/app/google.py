"""Asks Google who someone is, with OpenID Connect.

The browser is sent to Google with a random state, and comes back with it and a code that
only works together with our secret and the verifier. So a code that is stolen, or planted
in someone else's browser, is worth nothing.
"""

import base64
import binascii
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from typing import Self
from urllib.parse import urlencode

import httpx2

from app.settings import get_settings
from app.text import storable

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
TIMEOUT = httpx2.Timeout(10, connect=5)
CLOCK_SKEW_SECONDS = 60
MAX_NAME_LENGTH = 80


class GoogleError(Exception):
    """Google didn't say who it is, or it can't be trusted."""


@dataclass(frozen=True)
class Attempt:
    """What has to match when the browser comes back. Kept in a cookie until then."""

    state: str
    nonce: str
    verifier: str

    @classmethod
    def new(cls) -> Self:
        return cls(*(secrets.token_urlsafe(32) for _ in range(3)))

    def pack(self) -> str:
        return ".".join((self.state, self.nonce, self.verifier))

    @classmethod
    def unpack(cls, packed: str) -> Self | None:
        parts = packed.split(".")
        return cls(*parts) if len(parts) == 3 and all(parts) else None


@dataclass(frozen=True)
class GoogleUser:
    id: str  # never changes, unlike the address
    email: str
    name: str
    # Whether Google runs this mailbox itself. For any other address, Google only knows that
    # it was theirs once.
    owns_email: bool


def is_set_up() -> bool:
    settings = get_settings()
    return settings.google_client_id is not None and settings.google_client_secret is not None


def _redirect_uri() -> str:
    return f"{get_settings().app_url}/api/auth/google/callback"


def _encoded(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def login_url(attempt: Attempt) -> str:
    return f"{AUTHORIZE_URL}?" + urlencode(
        {
            "client_id": get_settings().google_client_id,
            "redirect_uri": _redirect_uri(),
            "response_type": "code",
            "scope": "openid email profile",
            "state": attempt.state,
            "nonce": attempt.nonce,
            "code_challenge": _encoded(hashlib.sha256(attempt.verifier.encode()).digest()),
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )


async def fetch_user(code: str, attempt: Attempt) -> GoogleUser:
    """Trades the code for who they are."""
    settings = get_settings()
    if settings.google_client_id is None or settings.google_client_secret is None:
        raise GoogleError("Google sign-in isn't set up")
    form = {
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret.get_secret_value(),
        "code": code,
        "code_verifier": attempt.verifier,
        "grant_type": "authorization_code",
        "redirect_uri": _redirect_uri(),
    }
    try:
        async with httpx2.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(TOKEN_URL, data=form)
    except httpx2.HTTPError as error:
        raise GoogleError(f"Can't reach Google ({type(error).__name__})") from None
    if response.status_code != 200:
        raise GoogleError(f"Google refused the code (HTTP {response.status_code})")
    try:
        claims = _claims(response.json()["id_token"])
    except (ValueError, KeyError, TypeError, AttributeError, binascii.Error):
        raise GoogleError("Google's reply couldn't be read") from None
    return _checked(claims, settings.google_client_id, attempt.nonce)


def _claims(id_token: str) -> dict[str, object]:
    """What the token says. Its signature isn't checked, because it came straight from Google
    over HTTPS, which proves the same (OpenID Connect Core, 3.1.3.7). Never use this for a
    token that arrived in any other way."""
    payload = id_token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    if not isinstance(claims, dict):
        raise ValueError
    return claims


def _checked(claims: dict[str, object], client_id: str, nonce: str) -> GoogleUser:
    expires, user_id, email = claims.get("exp"), claims.get("sub"), claims.get("email")
    if claims.get("iss") not in ISSUERS or claims.get("aud") != client_id:
        raise GoogleError("The token isn't for this app")
    if not isinstance(expires, int) or expires < time.time() - CLOCK_SKEW_SECONDS:
        raise GoogleError("The token has expired")
    if not secrets.compare_digest(str(claims.get("nonce")).encode(), nonce.encode()):
        raise GoogleError("The token is from another login")
    if not isinstance(user_id, str) or not user_id or not isinstance(email, str):
        raise GoogleError("The token doesn't say who it is")
    if claims.get("email_verified") is not True:
        raise GoogleError("Google hasn't confirmed this email address")
    name = storable(str(claims.get("name") or "")).strip() or email.split("@")[0]
    return GoogleUser(
        id=user_id,
        email=email,
        name=name[:MAX_NAME_LENGTH],
        owns_email=email.lower().endswith("@gmail.com") or bool(claims.get("hd")),
    )
