"""Turns saved scoring runs into something to read: one run's scores, or what changed.

Two runs with the same setup still differ a little, because the model words its answers
differently each time. So a comparison counts the questions that got better and worse, and
says when the difference is small enough to be luck.

To compare the last two runs: python -m app.evals.report
To compare any two, oldest first: python -m app.evals.report 2026-12-23-171501 2026-12-24-090000
"""

import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from math import comb
from pathlib import Path
from statistics import median

from app.evals.questions import Kind
from app.evals.retrieval import QuestionScore, RetrievalScore
from app.evals.runs import Result, Run, find_finished
from app.settings import get_settings

# Dollars per million tokens, from docs.voyageai.com/docs/pricing in December 2026. The
# first 200 million are free. Local models cost nothing.
EMBEDDING_PRICES = {"voyage-4-large": 0.12, "voyage-4": 0.06, "voyage-4-lite": 0.02}

# The usual cut-off: results this uneven would come up by luck less than 1 time in 20.
LUCK = 0.05


def share(marks: Sequence[bool]) -> str:
    if not marks:
        return "none to score"
    return f"{sum(marks) / len(marks):.1%} ({sum(marks)} of {len(marks)})"


def cost(run: Run) -> str:
    tokens = f"{run.embedding_tokens:,} embedding tokens"
    price = EMBEDDING_PRICES.get(run.setup.embedding_model)
    if price is None:
        return f"{tokens}, price unknown"
    return f"${run.embedding_tokens * price / 1_000_000:.5f} ({tokens})"


def scores(run: Run) -> list[tuple[str, str]]:
    results = run.results
    answerable = [r for r in results if r.question.kind is not Kind.UNANSWERABLE]
    unanswerable = [r for r in results if r.question.kind is Kind.UNANSWERABLE]
    supported = [r.judgement.supported.passed for r in results if r.judgement.supported]
    rows = []
    if answerable:
        search = RetrievalScore(tuple(QuestionScore(r.question, r.ranks) for r in answerable))
        rows += [
            (f"recall@{run.setup.passages}", f"{search.recall:.1%}"),
            ("MRR", f"{search.mrr:.3f}"),
        ]
    rows += [
        ("correct answers", share([r.judgement.correct.passed for r in answerable])),
        ("backed by sources", share(supported)),
        ("correct refusals", share([r.judgement.correct.passed for r in unanswerable])),
        ("wrongly refused", share([not r.answer.found for r in answerable])),
    ]
    if results:
        # The middle value: the first answer also waits for the model to load.
        rows += [
            ("search", f"{median(r.search_seconds for r in results) * 1000:.0f} ms"),
            ("first words after", f"{median(r.first_text_seconds for r in results):.1f} s"),
            ("whole answer after", f"{median(r.answer_seconds for r in results):.1f} s"),
        ]
    rows.append(("cost", cost(run)))
    return rows


def report(run: Run) -> str:
    lines = [f"{name:<19}{value}" for name, value in scores(run)]
    for result in run.results:
        judgement = result.judgement
        failed = [
            f"{name}: {verdict.reason}"
            for name, verdict in (
                ("wrong", judgement.correct),
                ("unsupported", judgement.supported),
            )
            if verdict and not verdict.passed
        ]
        if None in result.ranks:
            missing = sum(rank is None for rank in result.ranks)
            failed.append(f"not found by search: {missing} of {len(result.ranks)} passages")
        if failed:
            lines.append(f"\n- {result.question.id}: {result.question.question}")
            lines += [f"    {line}" for line in failed]
    return "\n".join(lines)


def compare(old: Run, new: Run) -> str:
    before = {r.question.id: r for r in old.results}
    # A question that was edited, added or removed would change the scores by itself.
    pairs = [
        (before[r.question.id], r)
        for r in new.results
        if r.question.id in before and before[r.question.id].question == r.question
    ]
    lines = [f"Compared with the run from {old.started.astimezone():%d %B %Y, %H:%M}", ""]
    lines += _changes(old, new)
    if not pairs:
        return "\n".join([*lines, "The two runs have no questions in common."])
    if len(pairs) < max(len(old.results), len(new.results)):
        lines.append(f"Comparing only the questions that are the same in both: {len(pairs)}")
    lines.append("")

    was = scores(replace(old, results=[a for a, _ in pairs]))
    now = scores(replace(new, results=[b for _, b in pairs]))
    # The cost comes last and is much longer, so it doesn't set the width of the column.
    width = max(len(value) for _, value in was[:-1])
    lines += [
        f"{name:<19}{a:<{width}}  ->  {b}" for (_, a), (name, b) in zip(was, now, strict=True)
    ]
    # Search gives the same result every time, so any change in it is real.
    lines += _flips("found by search", pairs, _found, can_be_luck=False)
    lines += _flips("correct", pairs, _correct)
    lines += _flips("backed by sources", pairs, _supported)
    return "\n".join(lines)


def _changes(old: Run, new: Run) -> list[str]:
    was, now = old.setup.model_dump(), new.setup.model_dump()
    changed = [name for name in now if was[name] != now[name]]
    if not changed:
        return ["Nothing in the setup changed, so any difference in the answers is luck."]
    lines = []
    for name in changed:
        # Fingerprints only say that something changed, so their values mean nothing to read.
        detail = (
            "" if name in ("questions", "documents", "code") else f" {was[name]} -> {now[name]}"
        )
        lines.append(f"changed: {name.replace('_', ' ')}{detail}")
    return lines


def _found(result: Result) -> bool | None:
    return None not in result.ranks if result.ranks else None


def _correct(result: Result) -> bool | None:
    return result.judgement.correct.passed


def _supported(result: Result) -> bool | None:
    return result.judgement.supported.passed if result.judgement.supported else None


def _flips(
    name: str,
    pairs: Sequence[tuple[Result, Result]],
    mark: Callable[[Result], bool | None],
    can_be_luck: bool = True,
) -> list[str]:
    """Which questions changed between pass and fail. Those without a mark in both runs,
    such as refusals, which have no sources to check, are left out."""
    marks = [(new.question.id, mark(old), mark(new)) for old, new in pairs]
    better = [i for i, was, now in marks if was is False and now is True]
    worse = [i for i, was, now in marks if was is True and now is False]
    if not better and not worse:
        return []
    lines = ["", f"{name}: {len(better)} better, {len(worse)} worse"]
    if can_be_luck:
        lucky = chance_of_luck(len(better), len(worse)) >= LUCK
        lines[-1] += " (could be luck)" if lucky else " (unlikely to be luck)"
    lines += [f"    + {i}" for i in better] + [f"    - {i}" for i in worse]
    return lines


def chance_of_luck(better: int, worse: int) -> float:
    """How often a split at least this uneven comes up if each change were a coin toss.

    This is the exact sign test, also known as McNemar's test.
    """
    total = better + worse
    if total == 0:
        return 1.0
    tail = sum(comb(total, k) for k in range(max(better, worse), total + 1)) / 2**total
    return min(1.0, 2 * tail)


def main(names: Sequence[str]) -> None:
    folder: Path = get_settings().data_dir / "evals" / "runs"
    if names:
        if len(names) != 2:
            raise SystemExit("Name two runs to compare, oldest first.")
        try:
            old, new = (Run.load(folder / f"{Path(n).stem}.jsonl") for n in names)
        except FileNotFoundError as error:
            raise SystemExit(f"There is no run called {Path(error.filename).stem}.") from None
        except ValueError:
            raise SystemExit("One of those runs can't be read by this version.") from None
    else:
        finished = find_finished(folder)
        if len(finished) < 2:
            raise SystemExit("There aren't two finished runs to compare yet.")
        old, new = finished[-2:]
    print(compare(old, new))


if __name__ == "__main__":
    main(sys.argv[1:])
