"""Saves each scoring run in its own file, so runs can be continued and compared.

A run is a text file in data/evals/runs. The first line says what was tested, and one line
is added per question as soon as it is marked. If the run is interrupted, nothing already
marked is lost: the same run can be picked up where it stopped.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict

import app
from app.evals.judge import Judgement
from app.evals.questions import Question
from app.generation.answer import Answer


class Setup(BaseModel):
    """Everything that could change the scores. A run is only continued if all of it matches."""

    model_config = ConfigDict(frozen=True)

    answer_model: str
    judge_model: str
    embedding_model: str
    prompt_version: str
    judge_version: str
    passages: int  # how many search returns
    questions: str  # these three are fingerprints: any change gives a different value
    documents: str
    code: str


class Result(BaseModel):
    """One question, answered and marked."""

    question: Question
    ranks: tuple[int | None, ...]  # where search found each source, 1 being first
    answer: Answer
    judgement: Judgement
    search_seconds: float
    first_text_seconds: float  # how long until the answer started to appear
    answer_seconds: float


class _Header(BaseModel):
    started: datetime
    questions: int
    setup: Setup


class _Line(BaseModel):
    embedding_tokens: int = 0
    result: Result | None = None


@dataclass
class Run:
    path: Path
    started: datetime
    question_count: int
    setup: Setup
    results: list[Result] = field(default_factory=list)
    embedding_tokens: int = 0

    @property
    def finished(self) -> bool:
        return len(self.results) == self.question_count

    @classmethod
    def start(cls, folder: Path, setup: Setup, question_count: int) -> Self:
        started = datetime.now(UTC)
        run = cls(folder / f"{started:%Y-%m-%d-%H%M%S}.jsonl", started, question_count, setup)
        folder.mkdir(parents=True, exist_ok=True)
        header = _Header(started=started, questions=question_count, setup=setup)
        # "x" refuses to replace a run that is already there.
        with run.path.open("x", encoding="utf-8") as file:
            file.write(header.model_dump_json() + "\n")
        return run

    @classmethod
    def load(cls, path: Path) -> Self:
        """Raises ValueError if the file isn't a run this version of the app can read."""
        # A line without its line break was cut off while being written, so it doesn't count.
        first, *rest = _whole_lines(path.read_bytes())
        header = _Header.model_validate_json(first)
        run = cls(path, header.started, header.questions, header.setup)
        for text in rest:
            run._add(_Line.model_validate_json(text))
        return run

    def add_embedding_tokens(self, tokens: int) -> None:
        self._write(_Line(embedding_tokens=tokens))

    def add_result(self, result: Result) -> None:
        self._write(_Line(result=result))

    def _write(self, line: _Line) -> None:
        with self.path.open("ab") as file:
            file.write(line.model_dump_json().encode() + b"\n")
        self._add(line)

    def _add(self, line: _Line) -> None:
        self.embedding_tokens += line.embedding_tokens
        if line.result is not None:
            self.results.append(line.result)


def _whole_lines(data: bytes) -> list[bytes]:
    lines = data.split(b"\n")[:-1]
    if not lines:
        raise ValueError("the file is empty")
    return lines


def find_unfinished(folder: Path, setup: Setup) -> Run | None:
    """The latest run, if it was interrupted and nothing has changed since."""
    paths = sorted(folder.glob("*.jsonl"))
    if not paths:
        return None
    data = paths[-1].read_bytes()
    try:
        header = _Header.model_validate_json(_whole_lines(data)[0])
        if header.setup != setup:
            return None
        run = Run.load(paths[-1])
    except ValueError:  # includes ValidationError: saved by a different version of the app
        return None
    if run.finished:
        return None
    # Drop a half-written last line, or the next one would be joined to it.
    whole = data.rfind(b"\n") + 1
    if whole < len(data):
        with paths[-1].open("r+b") as file:
            file.truncate(whole)
    return run


def find_finished(folder: Path) -> list[Run]:
    """Oldest first, leaving out any saved in a form this version can't read."""
    runs = []
    for path in sorted(folder.glob("*.jsonl")):
        try:
            run = Run.load(path)
        except ValueError:
            continue
        if run.finished:
            runs.append(run)
    return runs


def find_previous(run: Run) -> Run | None:
    """The last finished run before this one."""
    earlier = [r for r in find_finished(run.path.parent) if r.path.name < run.path.name]
    return earlier[-1] if earlier else None


def fingerprint(parts: Sequence[str]) -> str:
    # The length goes in too, so ["ab", "c"] and ["a", "bc"] differ.
    joined = "".join(f"{len(part)}:{part}" for part in parts)
    return hashlib.sha256(joined.encode()).hexdigest()[:12]


def questions_fingerprint(questions: Sequence[Question]) -> str:
    return fingerprint([q.model_dump_json() for q in questions])


def code_fingerprint() -> str:
    folder = Path(app.__file__).parent
    files = sorted(folder.rglob("*.py"))
    return fingerprint(
        [part for f in files for part in (str(f.relative_to(folder)), f.read_text("utf-8"))]
    )
