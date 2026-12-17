from collections.abc import Iterator

import pytest

from app.settings import Settings, get_settings


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_missing_password_names_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    with pytest.raises(SystemExit, match="POSTGRES_PASSWORD: Field required"):
        get_settings()


def test_errors_do_not_reveal_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "hunter2")
    monkeypatch.setenv("POSTGRES_PORT", "not-a-port")
    with pytest.raises(SystemExit) as error:
        get_settings()
    assert "POSTGRES_PORT" in str(error.value)
    assert "hunter2" not in str(error.value)
    assert "not-a-port" not in str(error.value)


def test_password_is_masked_and_escaped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "p@ss/word")
    settings = get_settings()
    assert "p@ss/word" not in repr(settings)
    assert settings.database_url.password == "p@ss/word"  # noqa: S105
    assert "p@ss" not in str(settings.database_url)
