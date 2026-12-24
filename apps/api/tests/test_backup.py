"""Runs scripts/backup.sh as the app does, in the database's image, with a pretend database."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[3] / "scripts" / "backup.sh"
IMAGE = "pgvector/pgvector:1.0.0-pg18"

# Stands in for pg_dump and pg_restore. FAIL says which of the two should fail.
PRETEND = """#!/bin/sh
[ "$FAIL" = "${0##*/}" ] && exit 1
for a in "$@"; do case $a in --file=*) echo dump > "${a#--file=}";; esac; done
exit 0
"""


@pytest.fixture
def data(tmp_path: Path) -> Path:
    for tool in ("pg_dump", "pg_restore"):
        (tmp_path / "bin").mkdir(exist_ok=True)
        (tmp_path / "bin" / tool).write_text(PRETEND)
        (tmp_path / "bin" / tool).chmod(0o755)
    for folder in ("uploads", "evals", "backups"):
        (tmp_path / "data" / folder).mkdir(parents=True)
    (tmp_path / "data" / "uploads" / "abc.pdf").write_text("a document")
    (tmp_path / "data" / "uploads" / ".half.part").write_text("still uploading")
    (tmp_path / "data" / "evals" / "questions.toml").write_text("questions")
    return tmp_path / "data"


def run(data: Path, commands: str, fail: str = "") -> str:
    """Runs shell commands in the container. `backup` is the script."""
    shell = 'backup() { bash /backup.sh "$@"; }; ' + commands
    result = subprocess.run(  # noqa: S603
        [
            *("docker", "run", "--rm", "--network", "none", "-e", f"FAIL={fail}"),
            # As you, so that the test may read the files it makes.
            *("--user", f"{os.getuid()}:{os.getgid()}"),
            *("-e", "TZ=Asia/Kolkata", "-v", f"{SCRIPT}:/backup.sh:ro", "-v", f"{data}:/data"),
            *("-v", f"{data.parent}/bin:/pretend:ro", IMAGE, "bash", "-c"),
            f"PATH=/pretend:$PATH; {shell}",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result.stdout


def names(data: Path) -> list[str]:
    return sorted(p.name for p in (data / "backups").iterdir() if not p.name.startswith("."))


def test_a_backup_holds_the_database_and_the_files(data: Path) -> None:
    run(data, "NOW='2026-12-25 03:00:10' backup; NOW='2026-12-26 03:00:10' backup")
    assert names(data) == ["2026-12-25-030010", "2026-12-26-030010"]
    for name in names(data):
        saved = data / "backups" / name
        assert (saved / "database.dump").read_text() == "dump\n"
        assert [p.name for p in (saved / "uploads").iterdir()] == ["abc.pdf"]
        assert (saved / "uploads" / "abc.pdf").read_text() == "a document"
        assert (saved / "evals" / "questions.toml").read_text() == "questions"


@pytest.mark.parametrize("tool", ["pg_dump", "pg_restore"])
def test_a_failed_backup_is_never_mistaken_for_a_good_one(data: Path, tool: str) -> None:
    assert "failed" in run(data, "backup || echo failed", fail=tool)
    assert names(data) == []


def test_one_is_due_each_night_even_if_the_computer_was_asleep(data: Path) -> None:
    (data / "backups" / "2026-12-25-030010").mkdir()
    times = {
        "2026-12-25 23:00": "no",
        "2026-12-26 02:59": "no",
        "2026-12-26 03:00": "due",
        "2026-12-26 11:30": "due",  # was asleep at 3
        "2027-01-01 01:00": "due",  # was off for days
    }
    checks = [f"NOW='{time}' backup due && echo due || echo no" for time in times]
    assert run(data, "; ".join(checks)).split() == list(times.values())


def test_the_first_backup_is_due_at_once(data: Path) -> None:
    assert run(data, "backup due && echo due") == "due\n"


def test_watching_makes_one_and_then_waits(data: Path) -> None:
    out = run(data, "CHECK_SECONDS=1 timeout 4 bash /backup.sh watch; cat /tmp/backup-status")
    assert out.count("Saved") == 1
    assert out.endswith("ok\n")
    assert len(names(data)) == 1


def test_watching_reports_failure_and_keeps_trying(data: Path) -> None:
    out = run(
        data,
        "CHECK_SECONDS=1 timeout 4 bash /backup.sh watch 2>&1; cat /tmp/backup-status",
        fail="pg_dump",
    )
    assert out.count("The backup failed") > 1
    assert out.endswith("failed\n")


def test_only_the_oldest_backups_are_deleted(data: Path) -> None:
    kept = ["photos", "2026-12-01-old-notes", "2025-01-01-0000001"]  # not made by the script
    old = [f"2026-12-{day:02}-030000" for day in range(10, 14)]
    for name in [*kept, *old, ".unfinished-2026-12-13-030000-aB3d", ".unfinished-mine"]:
        (data / "backups" / name).mkdir()
        (data / "backups" / name / "file").write_text("x")
    run(data, "export BACKUPS_KEPT=3; NOW='2026-12-14 03:00' backup")
    assert names(data) == sorted([*kept, *old[2:], "2026-12-14-030000"])
    left = {p.name for p in (data / "backups").iterdir() if p.name.startswith(".")}
    assert left == {".lock", ".unfinished-mine"}
    assert (data / "uploads" / "abc.pdf").read_text() == "a document"


def test_a_shared_document_survives_the_deletion_of_an_older_backup(data: Path) -> None:
    run(data, "export BACKUPS_KEPT=1; backup; sleep 1; backup")
    [name] = names(data)
    assert (data / "backups" / name / "uploads" / "abc.pdf").read_text() == "a document"


def test_nothing_is_deleted_when_the_new_backup_fails(data: Path) -> None:
    old = [f"2026-12-{day:02}-030000" for day in range(10, 14)]
    for name in old:
        (data / "backups" / name).mkdir()
    run(data, "export BACKUPS_KEPT=1; backup", fail="pg_dump")
    assert names(data) == old


@pytest.mark.parametrize("kept", ["0", "-1", "many"])
def test_a_wrong_setting_deletes_nothing(data: Path, kept: str) -> None:
    (data / "backups" / "2026-12-10-030000").mkdir()
    assert "stopped" in run(data, f"BACKUPS_KEPT={kept} bash /backup.sh || echo stopped")
    assert names(data) == ["2026-12-10-030000"]
