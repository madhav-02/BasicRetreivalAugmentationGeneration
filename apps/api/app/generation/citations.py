"""Turns the model's [n] markers into checked links to passages and pages.

The model is told to cite the numbered passages it was given. A small model can still
cite a number that doesn't exist, so every marker is checked: one that points nowhere is
removed rather than shown as a link to nothing. The rest are renumbered in the order they
first appear, so the reader sees [1], [2], [3] rather than [6], [2], [8].
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.retrieval.search import Hit

# [2], [1][3], [1, 3] or [1-3]. Up to three digits, so a bracketed year like [2024] is
# left alone instead of being mistaken for a citation.
MARKER = re.compile(r"\[\s*(\d{1,3}(?:\s*[,\u2013-]\s*\d{1,3})*)\s*\]")
# A run of markers written side by side, such as [1][3] or [2] [4].
MARKER_RUN = re.compile(rf"(?:{MARKER.pattern}(?:[ \t]*))+")
# Longest range expanded, so a mistake like [1-999] can't produce a huge list.
MAX_RANGE = 20


@dataclass(frozen=True)
class Citation:
    number: int  # as shown in the rewritten answer
    passage: Hit


@dataclass(frozen=True)
class CitedAnswer:
    text: str
    citations: list[Citation]
    # Numbers the model cited that matched no passage it was given.
    invalid: list[int]


def _numbers(marker_body: str) -> list[int]:
    numbers: list[int] = []
    for part in re.split(r"\s*,\s*", marker_body):
        bounds = [int(n) for n in re.split(r"\s*[\u2013-]\s*", part)]
        if len(bounds) == 2 and 0 < bounds[1] - bounds[0] < MAX_RANGE:
            numbers.extend(range(bounds[0], bounds[1] + 1))
        else:
            numbers.extend(bounds)
    return numbers


def resolve_citations(text: str, passages: Sequence[Hit]) -> CitedAnswer:
    """Checks and renumbers the citations in `text`, which cite `passages` from 1."""
    new_numbers: dict[int, int] = {}  # cited passage number -> number shown
    invalid: list[int] = []

    def rewrite(run: re.Match[str]) -> str:
        shown: list[int] = []
        for marker in MARKER.finditer(run.group(0)):
            for cited in _numbers(marker.group(1)):
                if not 1 <= cited <= len(passages):
                    if cited not in invalid:
                        invalid.append(cited)
                    continue
                number = new_numbers.setdefault(cited, len(new_numbers) + 1)
                if number not in shown:
                    shown.append(number)
        trailing = run.group(0)[len(run.group(0).rstrip()) :]
        return "".join(f"[{n}]" for n in sorted(shown)) + trailing if shown else ""

    rewritten = MARKER_RUN.sub(rewrite, text)
    # Removing a marker can leave a space before punctuation: "leave ." -> "leave."
    rewritten = re.sub(r"[ \t]+([.,;:!?])", r"\1", rewritten).strip()
    citations = [
        Citation(number, passages[cited - 1])
        for cited, number in sorted(new_numbers.items(), key=lambda item: item[1])
    ]
    return CitedAnswer(rewritten, citations, invalid)
