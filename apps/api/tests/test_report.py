from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.evals.judge import Judgement, Verdict
from app.evals.questions import Kind, Question
from app.evals.report import chance_of_luck, compare
from app.evals.runs import Result, Run, Setup, find_previous
from app.generation.answer import Answer
from tests.test_retrieval_score import source
from tests.test_runs import SETUP


def result(
    name: str,
    correct: bool = True,
    supported: bool | None = True,
    rank: int | None = 1,
    text: str = "",
) -> Result:
    verdict = None if supported is None else Verdict(supported, "")
    return Result(
        question=Question(
            id=name,
            kind=Kind.FACT,
            question=text or name,
            answer="x",
            sources=(source("any quote"),),
        ),
        ranks=(rank,),
        answer=Answer("x", supported is not None, [], [], [], 1, 1),
        judgement=Judgement(Verdict(correct, ""), verdict),
        search_seconds=0.02,
        first_text_seconds=1,
        answer_seconds=2,
    )


def run(*results: Result, setup: Setup = SETUP) -> Run:
    started = datetime(2026, 12, 23, 12, tzinfo=UTC)
    return Run(Path("x.jsonl"), started, len(results), setup, list(results))


def test_shows_scores_side_by_side_and_which_questions_flipped() -> None:
    old = run(result("a", correct=False, rank=None), result("b"), result("c"))
    new = run(
        result("a"),
        result("b", supported=False),
        result("c"),
        setup=SETUP.model_copy(update={"answer_model": "big", "code": "c2"}),
    )
    text = compare(old, new)
    assert "changed: answer model small -> big" in text
    assert "changed: code\n" in text
    assert "recall@8           66.7%" in text
    assert "correct answers    66.7% (2 of 3)" in text
    assert "->  100.0% (3 of 3)" in text
    assert "found by search: 1 better, 0 worse\n    + a" in text
    assert "correct: 1 better, 0 worse (could be luck)\n    + a" in text
    assert "backed by sources: 0 better, 1 worse (could be luck)\n    - b" in text


def test_a_clear_change_is_not_called_luck() -> None:
    names = "abcdef"
    text = compare(run(*(result(n, correct=False) for n in names)), run(*map(result, names)))
    assert "correct: 6 better, 0 worse (unlikely to be luck)" in text


def test_the_same_setup_says_differences_are_luck() -> None:
    assert "any difference in the answers is luck" in compare(run(result("a")), run(result("a")))


def test_only_unchanged_questions_are_compared() -> None:
    old = run(result("a"), result("edited", text="before"), result("removed"))
    new = run(result("a"), result("edited", correct=False, text="after"), result("added"))
    text = compare(old, new)
    assert "the same in both: 1\n" in text
    assert "correct answers    100.0% (1 of 1)  ->  100.0% (1 of 1)" in text
    assert "worse" not in text
    assert "no questions in common" in compare(run(result("a")), run(result("b")))


def test_a_refusal_has_no_sources_to_get_better_or_worse() -> None:
    text = compare(run(result("a", supported=None)), run(result("a")))
    assert "backed by sources:" not in text


@pytest.mark.parametrize(
    ("better", "worse", "chance"),
    # 5 to 0: 2 x 1/32. 6 to 0: 2 x 1/64. 3 to 1: 2 x (4 + 1)/16.
    [(0, 0, 1), (1, 1, 1), (5, 0, 0.0625), (6, 0, 0.03125), (0, 6, 0.03125), (3, 1, 0.625)],
)
def test_chance_of_luck_matches_hand_worked_values(better: int, worse: int, chance: float) -> None:
    assert chance_of_luck(better, worse) == chance


def test_the_previous_run_is_the_last_finished_one(tmp_path: Path) -> None:
    def save(day: int, questions: int) -> Run:
        saved = Run.start(tmp_path, SETUP, questions)
        saved.add_result(result("a"))
        saved.path = saved.path.rename(tmp_path / f"2026-01-0{day}-000000.jsonl")
        return saved

    first, second = save(1, 1), save(2, 1)
    save(3, 2)  # interrupted
    (tmp_path / "2026-01-04-000000.jsonl").write_text("older format\n")
    latest = save(5, 1)
    previous = find_previous(latest)
    assert previous is not None
    assert previous.path == second.path
    assert find_previous(first) is None
