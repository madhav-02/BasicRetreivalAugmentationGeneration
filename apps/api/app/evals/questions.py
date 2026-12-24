"""The test questions used to score the app, and the checks that keep them correct.

Questions live in one TOML file, data/evals/questions.toml. It quotes your documents, so
like everything in data/ it is never committed. A question looks like this:

    [[questions]]
    id = "notice-period"
    kind = "fact"
    question = "How much notice do I have to give?"
    answer = "Two months, in writing."

    [[questions.sources]]
    document = "contract.pdf"
    page = 4
    quote = "either party may terminate with two months' written notice"

List every passage the answer needs. Sources are quotes rather than passage ids, because
ids change each time a document is indexed again. An `unanswerable` question has no
answer or sources. `held_out = true` sets a question aside for the final test.

A follow-up also says what came before it, oldest first:

    history = [{ question = "How much leave do I get?", answer = "25 days." }]

To check the file, and that every quote is on its page in data/samples:
python -m app.evals.questions
"""

import re
import sys
import tomllib
import unicodedata
from collections import Counter
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import pypdfium2
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.generation.rewrite import Exchange
from app.settings import get_settings

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

# Shorter quotes could match unrelated text on the page.
MIN_QUOTE_LETTERS = 8


class Kind(StrEnum):
    FACT = "fact"  # stated directly in one passage
    EXACT = "exact"  # depends on an exact name, code or number
    TABLE = "table"  # read from a table
    MULTI = "multi"  # needs two or more passages
    UNANSWERABLE = "unanswerable"  # the documents don't say


class QuestionsError(Exception):
    """The questions can't be used. Holds every problem found, not only the first."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


class _Entry(BaseModel):
    # A misspelt field is an error, not something to ignore.
    model_config = ConfigDict(extra="forbid", frozen=True)


class Source(_Entry):
    document: Text  # file name
    page: int = Field(ge=1)  # counted from the start of the file, not the printed number
    quote: Text


class Question(_Entry):
    id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    kind: Kind
    question: Text
    answer: Text | None = None
    sources: tuple[Source, ...] = ()
    held_out: bool = False
    history: tuple[Exchange, ...] = ()  # what was said before a follow-up


def normalise(text: str) -> str:
    """Only the letters and digits, so line breaks, hyphens and table lines don't matter."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text)).casefold()


def _problems(question: Question) -> list[str]:
    if question.kind is Kind.UNANSWERABLE:
        if question.answer is not None or question.sources:
            return ["an unanswerable question can't have an answer or sources"]
        return []
    problems = []
    if question.answer is None:
        problems.append("answer is missing")
    needed = 2 if question.kind is Kind.MULTI else 1
    if len(question.sources) < needed:
        problems.append(f"a {question.kind} question needs at least {needed} source(s)")
    for source in question.sources:
        if Path(source.document).name != source.document:
            problems.append(f"document must be a file name, not a path: {source.document}")
        if len(normalise(source.quote)) < MIN_QUOTE_LETTERS:
            problems.append(f'quote is too short to identify a passage: "{source.quote}"')
    return problems


def load_questions(path: Path) -> list[Question]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise QuestionsError([f"{path} doesn't exist"]) from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise QuestionsError([f"{path.name} isn't valid TOML: {error}"]) from None

    entries = data.pop("questions", [])
    problems = [f"unknown setting at the top of the file: {name}" for name in data]
    if not isinstance(entries, list) or not entries:
        raise QuestionsError([*problems, "no [[questions]] found"])

    questions = []
    for number, entry in enumerate(entries, start=1):
        label = f"question {number}"
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            label += f" ({entry['id']})"
        try:
            question = Question.model_validate(entry)
        except ValidationError as error:
            for detail in error.errors():
                field = ".".join(str(part) for part in detail["loc"])
                problems.append(f"{label}: {field}: {detail['msg']}")
            continue
        problems += [f"{label}: {problem}" for problem in _problems(question)]
        questions.append(question)

    for name, count in Counter(q.id for q in questions).items():
        if count > 1:
            problems.append(f"id used {count} times: {name}")
    for text, count in Counter(normalise(q.question) for q in questions).items():
        if count > 1:
            ids = ", ".join(q.id for q in questions if normalise(q.question) == text)
            problems.append(f"same question asked {count} times: {ids}")
    if problems:
        raise QuestionsError(problems)
    return questions


def check_sources(questions: list[Question], documents_dir: Path) -> None:
    """Checks each quote against the PDF itself, not our own reading of it.

    That way a question also catches text that our parser loses.
    """
    problems = []
    pages: dict[str, list[str] | None] = {}
    for question in questions:
        for source in question.sources:
            name = source.document
            if name not in pages:
                pages[name] = _page_texts(documents_dir / name)
            texts = pages[name]
            if texts is None:
                problem = f"{name} is missing from {documents_dir} or can't be read"
            elif source.page > len(texts):
                problem = f"{name} has {len(texts)} pages, not {source.page}"
            elif normalise(source.quote) not in texts[source.page - 1]:
                problem = f'not on page {source.page} of {name}: "{source.quote}"'
                found = [n for n, t in enumerate(texts, 1) if normalise(source.quote) in t]
                if found:
                    problem += f" (found on page {', '.join(map(str, found))})"
            else:
                continue
            problems.append(f"{question.id}: {problem}")
    if problems:
        raise QuestionsError(problems)


def _page_texts(path: Path) -> list[str] | None:
    try:
        with pypdfium2.PdfDocument(path) as pdf:
            return [normalise(page.get_textpage().get_text_bounded()) for page in pdf]
    except (FileNotFoundError, pypdfium2.PdfiumError):
        return None


def main() -> None:
    data_dir = get_settings().data_dir
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else data_dir / "evals" / "questions.toml"
    try:
        questions = load_questions(path)
        check_sources(questions, data_dir / "samples")
    except QuestionsError as error:
        print(f"{len(error.problems)} problem(s) found:")
        for problem in error.problems:
            print(f"- {problem}")
        sys.exit(1)
    kinds = Counter(q.kind for q in questions)
    held_out = sum(q.held_out for q in questions)
    print(f"{len(questions)} questions are valid, {held_out} set aside for the final test")
    print(", ".join(f"{kind}: {kinds[kind]}" for kind in Kind))


if __name__ == "__main__":
    main()
