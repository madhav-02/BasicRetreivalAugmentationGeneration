import asyncio
import hashlib

import httpx2
import pytest

from app import passwords

GOOD = "correct horse battery"


def reply_with(monkeypatch: pytest.MonkeyPatch, reply: httpx2.Response | None) -> list[str]:
    """Stands in for Have I Been Pwned. Returns the addresses it was asked for."""
    asked: list[str] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        asked.append(str(request.url))
        if reply is None:
            raise httpx2.ConnectError("offline")
        return reply

    real = httpx2.AsyncClient
    transport = httpx2.MockTransport(handle)
    monkeypatch.setattr(
        httpx2, "AsyncClient", lambda **options: real(transport=transport, **options)
    )
    return asked


def test_a_hash_fits_only_its_own_password() -> None:
    async def run() -> None:
        first, second = [await passwords.hash_password(GOOD) for _ in range(2)]
        assert first.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
        assert first != second  # each has its own salt
        assert await passwords.verify_password(first, GOOD)
        assert not await passwords.verify_password(first, GOOD + "!")
        assert not await passwords.verify_password(None, GOOD)
        assert not passwords.is_outdated(first)

    asyncio.run(run())


@pytest.mark.parametrize("password", ["fourteen chars", "x" * 129])
def test_passwords_of_a_bad_length_are_refused(password: str) -> None:
    with pytest.raises(passwords.UnsuitablePasswordError, match="characters"):
        asyncio.run(passwords.check_new_password(password))


@pytest.mark.parametrize(("times", "refused"), [(12, True), (0, False)])
def test_leaked_passwords_are_refused_without_being_sent(
    monkeypatch: pytest.MonkeyPatch, times: int, refused: bool
) -> None:
    digest = hashlib.sha1(GOOD.encode(), usedforsecurity=False).hexdigest().upper()
    asked = reply_with(monkeypatch, httpx2.Response(200, text=f"ABC:3\r\n{digest[5:]}:{times}"))
    if refused:
        with pytest.raises(passwords.UnsuitablePasswordError, match="data leak"):
            asyncio.run(passwords.check_new_password(GOOD))
    else:
        asyncio.run(passwords.check_new_password(GOOD))
    assert asked == [passwords.LEAKED_URL + digest[:5]]


def test_signing_up_still_works_when_leaks_cannot_be_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reply_with(monkeypatch, None)
    asyncio.run(passwords.check_new_password(GOOD))
