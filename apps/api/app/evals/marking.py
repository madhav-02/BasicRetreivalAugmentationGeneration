"""Checks the judge against a person: you mark some answers, and it counts agreement.

The file to mark doesn't show the judge's marks, because seeing them would sway yours.
They are kept beside it in a .json file.

After filling in the file: python -m app.evals.marking
"""

import json
import re
from collections.abc import Sequence
from pathlib import Path

from app.evals.judge import Judgement
from app.evals.questions import Question, QuestionsError
from app.generation.answer import Answer, source_label
from app.settings import get_settings

MARKING_FILE = "to-mark.md"
SAMPLE_SIZE = 10

INTRO = """\
# Mark these answers

After each answer, write yes or no on the two lines:

- Correct: does it say the same as the expected answer?
- Supported: do the sources shown back up everything it says?

Then run: python -m app.evals.marking
"""

# Text from questions, answers and documents is always quoted with "> ", so nothing in it
# can be mistaken for these lines.
HEADING = re.compile(r"^## (\S+)$")
MARK = re.compile(r"^(Correct|Supported) \(yes/no\):(.*)$")

Marks = dict[str, dict[str, bool]]
Marked = tuple[Question, Answer, Judgement]


def choose(answers: Sequence[Marked]) -> list[Marked]:
    """Up to half are ones the judge failed: it must be right about both kinds."""
    # Refusals are marked by code, so there is no judge to check.
    judged = [a for a in answers if a[1].found]
    failed = [a for a in judged if not _all_passed(a[2])]
    passed = [a for a in judged if _all_passed(a[2])]
    fails = min(len(failed), max(SAMPLE_SIZE // 2, SAMPLE_SIZE - len(passed)))
    chosen = _spread(failed, fails) + _spread(passed, SAMPLE_SIZE - fails)
    # In file order, so the position doesn't give away what the judge thought.
    return [a for a in judged if a in chosen]


def _all_passed(judgement: Judgement) -> bool:
    return judgement.correct.passed and (judgement.supported is None or judgement.supported.passed)


def _spread(items: list[Marked], count: int) -> list[Marked]:
    """`count` items from across the whole list, not only its start."""
    if count >= len(items):
        return items
    return [items[i * len(items) // count] for i in range(count)]


def write_marking_file(path: Path, answers: Sequence[Marked]) -> bool:
    """False, leaving the file alone, if someone has started marking it."""
    if path.exists() and any(
        (match := MARK.match(line)) and match[2].strip()
        for line in path.read_text(encoding="utf-8").splitlines()
    ):
        return False
    sections, judge = [INTRO], {}
    for question, answer, judgement in choose(answers):
        sources = "\n\n".join(
            f"[{c.number}] {source_label(c.passage)}\n{c.passage.text}" for c in answer.citations
        )
        sections.append(
            f"## {question.id}\n\n"
            f"Question\n{_quote(question.question)}\n\n"
            f"Expected answer\n{_quote(question.answer or 'None: the documents do not say.')}\n\n"
            f"The app's answer\n{_quote(answer.text)}\n\n"
            f"Sources it cited\n{_quote(sources or 'None')}\n\n"
            "Correct (yes/no):\n\nSupported (yes/no):\n"
        )
        judge[question.id] = {
            "correct": judgement.correct.passed,
            "supported": judgement.supported is not None and judgement.supported.passed,
        }
    path.write_text("\n".join(sections), encoding="utf-8")
    path.with_suffix(".json").write_text(json.dumps(judge, indent=2), encoding="utf-8")
    return True


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" for line in text.splitlines())


def read_marks(path: Path) -> Marks:
    marks: Marks = {}
    problems = []
    current = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if heading := HEADING.match(line):
            current = heading[1]
            marks[current] = {}
        elif current and (match := MARK.match(line)):
            value = match[2].strip().casefold()
            if value in ("yes", "y", "no", "n"):
                marks[current][match[1].casefold()] = value.startswith("y")
            else:
                problems.append(f"{current}: {match[1]} needs yes or no")
    if problems:
        raise QuestionsError(problems)
    return marks


def compare(yours: Marks, judge: Marks) -> str:
    lines = []
    for name in ("correct", "supported"):
        pairs = {i: (yours[i][name], judge[i][name]) for i in judge}
        agreed = sum(you == it for you, it in pairs.values())
        lines.append(f"{name}: the judge agreed with you on {agreed} of {len(pairs)}")
        # Passing a bad answer is worse than failing a good one: it hides a problem.
        for question_id, (you, it) in pairs.items():
            if you != it:
                said = "passed one you failed" if it else "failed one you passed"
                lines.append(f"  - {question_id}: {said}")
    return "\n".join(lines)


def main() -> None:
    path = get_settings().data_dir / "evals" / MARKING_FILE
    try:
        judge: Marks = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        yours = read_marks(path)
    except FileNotFoundError:
        raise SystemExit("Nothing to compare yet. Run: python -m app.evals.scorecard") from None
    except QuestionsError as error:
        raise SystemExit(str(error)) from None
    missing = [i for i in judge if yours.get(i, {}).keys() != {"correct", "supported"}]
    if missing:
        raise SystemExit(f"These lost their yes/no lines: {', '.join(missing)}")
    print(compare(yours, judge))


if __name__ == "__main__":
    main()
