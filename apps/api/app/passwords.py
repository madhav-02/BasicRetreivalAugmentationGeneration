"""Checks and hashes passwords. Only their hashes are ever stored."""

import asyncio
import hashlib
import logging
import secrets
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import cache

import httpx2
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

logger = logging.getLogger(__name__)

MIN_LENGTH = 15
MAX_LENGTH = 128

# Argon2id, with a new random salt every time.
_hasher = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=4)
# Each hash takes 64 MB. The rest wait their turn, so many logins at once can't use up the memory.
_threads = ThreadPoolExecutor(max_workers=2, thread_name_prefix="password")

LEAKED_URL = "https://api.pwnedpasswords.com/range/"
LEAKED_TIMEOUT = httpx2.Timeout(3)


class UnsuitablePasswordError(Exception):
    """Says why, in words for the person choosing it."""


def _prepared(password: str) -> str:
    """The same password gives the same characters on every keyboard."""
    return unicodedata.normalize("NFKC", password)


async def _run[T](work: Callable[[], T]) -> T:
    return await asyncio.get_running_loop().run_in_executor(_threads, work)


async def hash_password(password: str) -> str:
    return await _run(lambda: _hasher.hash(_prepared(password)))


@cache
def _nobodys_hash() -> str:
    return _hasher.hash(secrets.token_urlsafe())


def _matches(password_hash: str | None, password: str) -> bool:
    try:
        _hasher.verify(password_hash or _nobodys_hash(), _prepared(password))
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


async def verify_password(password_hash: str | None, password: str) -> bool:
    """Takes as long when there is no hash, so the time doesn't tell who has an account."""
    if len(password) > MAX_LENGTH:
        return False
    return await _run(lambda: _matches(password_hash, password))


def is_outdated(password_hash: str) -> bool:
    """Whether it was made with other settings than today's."""
    return _hasher.check_needs_rehash(password_hash)


async def check_new_password(password: str) -> None:
    """Raises UnsuitablePasswordError if it is too easy to guess."""
    length = len(_prepared(password))
    if length < MIN_LENGTH:
        raise UnsuitablePasswordError(f"Use at least {MIN_LENGTH} characters for your password")
    if max(length, len(password)) > MAX_LENGTH:
        raise UnsuitablePasswordError(f"Use at most {MAX_LENGTH} characters for your password")
    if await _is_leaked(password):
        raise UnsuitablePasswordError(
            "This password has appeared in a data leak, so it is easy to guess. Choose another one."
        )


async def _is_leaked(password: str) -> bool:
    """Asks Have I Been Pwned. It is sent only the first 5 characters of the password's SHA-1,
    which thousands of passwords share, and the rest is compared here."""
    digest = hashlib.sha1(_prepared(password).encode(), usedforsecurity=False).hexdigest().upper()
    prefix, rest = digest[:5], digest[5:]
    try:
        async with httpx2.AsyncClient(timeout=LEAKED_TIMEOUT) as client:
            # Padding hides from the network how many matches there were. Those count as 0.
            response = await client.get(LEAKED_URL + prefix, headers={"Add-Padding": "true"})
            response.raise_for_status()
    except httpx2.HTTPError as error:
        # People can still sign up when it can't be reached.
        logger.warning(
            "Could not check for leaked passwords",
            extra={"fields": {"error": type(error).__name__}},
        )
        return False
    found = dict(line.split(":", 1) for line in response.text.splitlines() if ":" in line)
    return int(found.get(rest, "0")) > 0
