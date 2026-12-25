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
# A run of markers written side by side, such as [1][3] or [2] [4], with the spaces around it.
MARKER_RUN = re.compile(rf"[ \t]*(?:{MARKER.pattern}[ \t]*)+")
PUNCTUATION = tuple(".,;:!?")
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
        whole = run.group(0)
        before = whole[: len(whole) - len(whole.lstrip())]
        after = whole[len(whole.rstrip()) :]
        ends_clause = text[run.end() : run.end() + 1] in PUNCTUATION
        if shown:
            markers = "".join(f"[{n}]" for n in sorted(shown))
            return before + markers + ("" if ends_clause else after)
        # Without its markers, only one of the spaces around them is needed, or none before a
        # full stop: "25 days [9]." -> "25 days."
        return "" if ends_clause else before or after

    rewritten = MARKER_RUN.sub(rewrite, text).strip()
    citations = [
        Citation(number, passages[cited - 1])
        for cited, number in sorted(new_numbers.items(), key=lambda item: item[1])
    ]
    return CitedAnswer(rewritten, citations, invalid)


class CitationStream:
    """Renumbers citations while an answer is still being written.

    Text is passed on as soon as it can't be part of an unfinished marker such as "[1",
    so the reader sees [1], [2] as they appear rather than the model's own numbers.
    `finish` returns the checked answer, whose text is the version to keep: it also
    tidies spacing that can only be fixed once the whole answer is known.
    """

    # An unclosed "[" further back than this is ordinary text, not a marker being written.
    HOLD_CHARS = 16

    def __init__(self, passages: Sequence[Hit]) -> None:
        self._passages = passages
        self._raw: list[str] = []
        self._pending = ""
        self._numbers: dict[int, int] = {}

    def feed(self, delta: str) -> str:
        """Adds the next piece of the answer and returns the text that is ready to show."""
        self._raw.append(delta)
        self._pending += delta
        cut = len(self._pending)
        opening = self._pending.rfind("[")
        unclosed = opening != -1 and "]" not in self._pending[opening:]
        if unclosed and len(self._pending) - opening <= self.HOLD_CHARS:
            cut = opening
        ready, self._pending = self._pending[:cut], self._pending[cut:]
        return self._rewrite(ready)

    def finish(self) -> tuple[str, CitedAnswer]:
        """The last text to show, and the checked answer as a whole."""
        tail, self._pending = self._rewrite(self._pending), ""
        return tail, resolve_citations("".join(self._raw), self._passages)

    def _rewrite(self, text: str) -> str:
        def renumber(marker: re.Match[str]) -> str:
            shown = sorted(
                {
                    self._numbers.setdefault(cited, len(self._numbers) + 1)
                    for cited in _numbers(marker.group(1))
                    if 1 <= cited <= len(self._passages)
                }
            )
            return "".join(f"[{n}]" for n in shown)

        return MARKER.sub(renumber, text)
