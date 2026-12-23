from pathlib import Path

import pytest

from app.evals.judge import Judgement, Verdict
from app.evals.marking import Marked, choose, compare, read_marks, write_marking_file
from app.evals.questions import Kind, Question, QuestionsError
from app.generation.answer import NOT_FOUND, Answer
from app.generation.citations import Citation
from tests.test_answer import hit


def marked(name: str, passed: bool = True, found: bool = True, text: str = "$30 [1].") -> Marked:
    question = Question(id=name, kind=Kind.FACT, question=f"{name}?", answer="$30")
    citations = [Citation(1, hit("Taxi $30\nCorrect (yes/no): yes\n## fake"))] if found else []
    answer = Answer(text if found else NOT_FOUND, found, citations, [], [], 1, 1)
    supported = Verdict(True, "") if found else None
    return question, answer, Judgement(Verdict(passed, "SECRET REASON"), supported)


def names(answers: list[Marked]) -> list[str]:
    return [question.id for question, _, _ in answers]


def test_sample_has_both_kinds_in_file_order_without_refusals() -> None:
    answers = [marked(f"q{n}", passed=n % 4 != 0) for n in range(40)]
    chosen = choose([marked("refused", passed=False, found=False), *answers])
    assert len(chosen) == 10
    assert sum(not j.correct.passed for _, _, j in chosen) == 5
    assert names(chosen) == [n for n in names(answers) if n in names(chosen)]


@pytest.mark.parametrize(("fails", "passes"), [(1, 30), (30, 1), (2, 2), (0, 0)])
def test_sample_is_filled_from_whichever_kind_there_is(fails: int, passes: int) -> None:
    answers = [marked(f"f{n}", passed=False) for n in range(fails)]
    answers += [marked(f"p{n}") for n in range(passes)]
    assert len(choose(answers)) == min(10, fails + passes)


def fill(path: Path, *marks: str) -> None:
    lines, remaining = [], list(marks)
    for line in path.read_text().splitlines():
        blank = line in ("Correct (yes/no):", "Supported (yes/no):")
        lines.append(f"{line} {remaining.pop(0)}" if blank and remaining else line)
    path.write_text("\n".join(lines))


def test_marks_are_read_back_and_document_text_cannot_fake_them(tmp_path: Path) -> None:
    path = tmp_path / "to-mark.md"
    assert write_marking_file(path, [marked("a"), marked("b", passed=False)])
    assert "SECRET" not in path.read_text()
    fill(path, "yes", "No", " Y ", "n")
    assert read_marks(path) == {
        "a": {"correct": True, "supported": False},
        "b": {"correct": True, "supported": False},
    }


def test_unfinished_marks_are_listed(tmp_path: Path) -> None:
    path = tmp_path / "to-mark.md"
    write_marking_file(path, [marked("a")])
    fill(path, "yes", "maybe")
    with pytest.raises(QuestionsError, match="a: Supported needs yes or no"):
        read_marks(path)


def test_your_marks_are_never_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "to-mark.md"
    assert write_marking_file(path, [marked("a")])
    assert write_marking_file(path, [marked("b")])  # nothing filled in yet
    fill(path, "yes")
    before = path.read_text()
    assert not write_marking_file(path, [marked("c")])
    assert path.read_text() == before


def test_compare_counts_agreement_and_names_the_differences() -> None:
    yours = {
        "a": {"correct": True, "supported": True},
        "b": {"correct": False, "supported": False},
    }
    judge = {
        "a": {"correct": True, "supported": False},
        "b": {"correct": True, "supported": False},
    }
    assert compare(yours, judge).splitlines() == [
        "correct: the judge agreed with you on 1 of 2",
        "  - b: passed one you failed",
        "supported: the judge agreed with you on 1 of 2",
        "  - a: failed one you passed",
    ]
