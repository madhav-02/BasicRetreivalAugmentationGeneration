from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.settings import get_settings
from tests.test_upload import PDF, stored_files, upload

MB = 1024 * 1024


def pdf(name: str, megabytes: float) -> bytes:
    return (PDF + name.encode()).ljust(int(megabytes * MB), b" ")


@pytest.fixture(autouse=True)
def small_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "max_storage_mb_per_person", 2)
    monkeypatch.setattr(get_settings(), "max_storage_mb", 3)


def test_one_person_can_only_fill_their_part(
    client: TestClient, stranger: TestClient, uploads_dir: Path
) -> None:
    first = upload(client, pdf("a", 1)).json()["id"]
    assert upload(client, pdf("b", 1)).status_code == 201  # exactly full
    refused = upload(client, PDF)
    assert (refused.status_code, "2 MB in all" in refused.json()["detail"]) == (413, True)
    assert len(stored_files(uploads_dir)) == 2
    # A file they already have is still called a duplicate.
    assert upload(client, pdf("a", 1)).status_code == 409

    assert upload(stranger, PDF).status_code == 201
    client.delete(f"/documents/{first}")
    assert upload(client, pdf("c", 1)).status_code == 201


def test_the_whole_app_has_a_limit_and_shared_files_count_once(
    client: TestClient, stranger: TestClient, uploads_dir: Path
) -> None:
    for browser in (client, stranger):
        assert upload(browser, pdf("shared", 1.5)).status_code == 201
    refused = upload(stranger, pdf("too much", 0.6))
    assert refused.status_code == 413
    assert upload(client, pdf("mine", 0.5)).status_code == 201
    get_settings().max_storage_mb_per_person = 3  # put back by small_limits
    refused = upload(stranger, pdf("more", 1.5))
    assert (refused.status_code, "no room" in refused.json()["detail"]) == (507, True)
    assert len(stored_files(uploads_dir)) == 2


def test_uploads_at_once_cannot_share_the_last_of_the_room(
    client: TestClient, uploads_dir: Path
) -> None:
    files = [pdf(name, 0.9) for name in "abcd"]
    with ThreadPoolExecutor(len(files)) as pool:
        statuses = sorted(r.status_code for r in pool.map(lambda f: upload(client, f), files))
    assert statuses == [201, 201, 413, 413]
    assert len(stored_files(uploads_dir)) == 2
