from pathlib import Path

import pytest

from app.evals.runs import Run, Setup, find_unfinished, fingerprint

SETUP = Setup(
    answer_model="small",
    judge_model="small",
    embedding_model="voyage-4",
    prompt_version="1",
    judge_version="1",
    passages=8,
    questions="q1",
    documents="d1",
    code="c1",
)


def test_nothing_to_continue_without_runs(tmp_path: Path) -> None:
    assert find_unfinished(tmp_path / "runs", SETUP) is None


@pytest.mark.parametrize("name", list(Setup.model_fields))
def test_a_run_is_not_continued_after_any_change(tmp_path: Path, name: str) -> None:
    run = Run.start(tmp_path, SETUP, question_count=3)
    assert find_unfinished(tmp_path, SETUP) == run
    changed = SETUP.model_copy(update={name: 9 if name == "passages" else "other"})
    assert find_unfinished(tmp_path, changed) is None


@pytest.mark.parametrize("content", [b"", b"{", b"not a run\n", b'{"old": "format"}\n'])
def test_unreadable_runs_are_left_alone(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "2026-01-01-000000.jsonl"
    path.write_bytes(content)
    assert find_unfinished(tmp_path, SETUP) is None
    assert path.read_bytes() == content


def test_fingerprints_notice_moved_boundaries() -> None:
    assert fingerprint(["ab", "c"]) != fingerprint(["a", "bc"])
