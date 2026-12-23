import shutil
import sys
from pathlib import Path

import pytest

from app.evals.questions import (
    Kind,
    QuestionsError,
    check_sources,
    load_questions,
    main,
    normalise,
)
from app.settings import get_settings

FIXTURES = Path(__file__).parent / "fixtures"
HANDBOOK_PAGE = 2
HANDBOOK_QUOTE = "within 30 days using form EX-204"  # runs over a line break in the PDF

FACT = """
[[questions]]
id = "taxi"
kind = "fact"
question = "What is the taxi limit?"
answer = "It depends."
sources = [{ document = "handbook.pdf", page = 1, quote = "a long enough quote" }]
"""
UNANSWERABLE = """
[[questions]]
id = "moon"
kind = "unanswerable"
question = "How far is the moon?"
held_out = true
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "questions.toml"
    path.write_text(text, encoding="utf-8")
    return path


def problems(tmp_path: Path, text: str) -> list[str]:
    with pytest.raises(QuestionsError) as caught:
        load_questions(write(tmp_path, text))
    return caught.value.problems


def test_valid_questions_load(tmp_path: Path) -> None:
    taxi, moon = load_questions(write(tmp_path, FACT + UNANSWERABLE))
    assert (taxi.id, taxi.kind, taxi.held_out) == ("taxi", Kind.FACT, False)
    assert (taxi.sources[0].document, taxi.sources[0].page) == ("handbook.pdf", 1)
    assert (moon.answer, moon.sources, moon.held_out) == (None, (), True)


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ('answer = "It depends."', "", "answer is missing"),
        ('answer = "It depends."', 'answer = "  "', "at least 1 character"),
        ('answer = "It depends."', 'anwser = "It depends."', "anwser: Extra inputs"),
        ('kind = "fact"', 'kind = "facts"', "kind: Input should be"),
        ('kind = "fact"', 'kind = "multi"', "needs at least 2 source"),
        ('kind = "fact"', 'kind = "unanswerable"', "can't have an answer or sources"),
        ('id = "taxi"', 'id = "Taxi limit"', "id: String should match"),
        ("page = 1", "page = 0", "sources.0.page"),
        ('"handbook.pdf"', '"../handbook.pdf"', "must be a file name"),
        ('"a long enough quote"', '"the - a"', "too short"),
    ],
)
def test_invalid_entries_are_rejected(tmp_path: Path, old: str, new: str, expected: str) -> None:
    assert old in FACT
    found = problems(tmp_path, FACT.replace(old, new))
    assert any(expected in problem for problem in found), found
    assert all(problem.startswith("question 1") for problem in found)


def test_every_problem_is_reported_at_once(tmp_path: Path) -> None:
    found = problems(tmp_path, FACT.replace("page = 1", "page = 0") + UNANSWERABLE * 2)
    assert len(found) == 3
    assert "id used 2 times: moon" in found
    assert "same question asked 2 times: moon, moon" in found


@pytest.mark.parametrize(
    ("text", "expected"),
    [("", "no [[questions]] found"), ("[[questions]", "isn't valid TOML")],
)
def test_unusable_files_are_explained(tmp_path: Path, text: str, expected: str) -> None:
    assert expected in problems(tmp_path, text)[0]


def test_a_missing_file_is_explained(tmp_path: Path) -> None:
    with pytest.raises(QuestionsError, match="doesn't exist"):
        load_questions(tmp_path / "none.toml")


def test_normalise_ignores_layout() -> None:
    assert normalise("| Of\ufb01ce-\nhours |") == normalise("office hours")


def with_source(tmp_path: Path, page: int, quote: str, document: str = "handbook.pdf") -> str:
    text = FACT.replace("page = 1", f"page = {page}").replace("a long enough quote", quote)
    questions = load_questions(write(tmp_path, text.replace("handbook.pdf", document)))
    try:
        check_sources(questions, FIXTURES)
    except QuestionsError as error:
        return str(error)
    return ""


def test_quotes_are_checked_against_the_pdf(tmp_path: Path) -> None:
    quote = HANDBOOK_QUOTE
    assert with_source(tmp_path, HANDBOOK_PAGE, quote) == ""
    wrong_page = with_source(tmp_path, HANDBOOK_PAGE + 1, quote)
    assert f"(found on page {HANDBOOK_PAGE})" in wrong_page
    assert "has 3 pages, not 9" in with_source(tmp_path, 9, quote)
    assert "not on page 1" in with_source(tmp_path, 1, "words that are not there")
    assert "is missing" in with_source(tmp_path, 1, quote, "other.pdf")


def test_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    monkeypatch.setattr(sys, "argv", ["questions"])
    for folder in ("samples", "evals"):
        (tmp_path / folder).mkdir()
    shutil.copy(FIXTURES / "handbook.pdf", tmp_path / "samples")

    write(tmp_path / "evals", FACT)
    with pytest.raises(SystemExit) as stopped:
        main()
    assert stopped.value.code == 1
    assert "1 problem(s) found" in capsys.readouterr().out

    write(tmp_path / "evals", UNANSWERABLE)
    main()
    assert "1 questions are valid, 1 set aside" in capsys.readouterr().out
