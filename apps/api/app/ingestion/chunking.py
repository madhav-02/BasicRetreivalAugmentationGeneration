"""Splits a parsed document into passages ("chunks") that are searched on their own.

Passages follow the document's structure. Paragraphs are only cut when one is too long
to fit. Short neighbouring sections share a passage, with their own headings written into
its text, so tiny passages don't lose the context that makes them findable.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import chain, groupby

from app.ingestion.parsing import Block

# Sizes are in estimated tokens, the units models read text in: about 4 characters each
# in English, but about 1 per character in Chinese, Japanese and Korean. An estimate is
# close enough, since no model limit is anywhere near these sizes.
# Small enough that a passage is about one topic. At 500, manuals made of many short
# sections gave passages mixing several topics, whose embeddings matched none of them well.
TARGET_TOKENS = 250
# A table up to this size stays whole rather than being cut into row groups.
MAX_TABLE_TOKENS = 1000
CHARS_PER_TOKEN = 4

# A space after . ! or ? when the next word isn't lowercase (so "3.5", "e.g. for" and
# "etc. and" stay whole), or straight after a Chinese or Japanese full stop.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[^a-z\s])|(?<=[\u3002\uff01\uff1f])\s*(?=\S)")
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]")


def estimate_tokens(text: str) -> int:
    cjk = len(CJK.findall(text))
    return cjk + -(-(len(text) - cjk) // CHARS_PER_TOKEN)  # rounded up


# First page, last page, text.
type _Piece = tuple[int | None, int | None, str]


@dataclass(frozen=True)
class Chunk:
    position: int
    text: str
    headings: tuple[str, ...]
    page_start: int | None  # empty for files without pages
    page_end: int | None

    def text_to_embed(self, title: str) -> str:
        """The passage with where it comes from, so "the limit is $45" can be found by
        a question about expenses even when the word isn't in the passage itself."""
        context = " > ".join((title, *self.headings))
        return f"{context}\n\n{self.text}"


@dataclass
class _Draft:
    """A passage being assembled from one or more sections."""

    parts: list[tuple[tuple[str, ...], str]]  # (section headings, text)
    page_start: int | None
    page_end: int | None

    @property
    def headings(self) -> tuple[str, ...]:
        return _shared_headings([h for h, _ in self.parts])

    @property
    def text(self) -> str:
        if len(self.parts) == 1:
            return self.parts[0][1]
        # Sections that joined this passage keep their own headings in the text.
        shared = len(self.headings)
        return "\n\n".join(
            "\n".join([" > ".join(h[shared:]), text]) if h[shared:] else text
            for h, text in self.parts
        )


def chunk_blocks(blocks: tuple[Block, ...] | list[Block]) -> list[Chunk]:
    drafts: list[_Draft] = []
    for headings, section in groupby(blocks, key=lambda b: b.headings):
        for start, end, text in _pack_section(list(section)):
            draft = _Draft([(headings, text)], start, end)
            if drafts and _can_join(drafts[-1], draft):
                drafts[-1].parts.extend(draft.parts)
                drafts[-1].page_end = _last_page([drafts[-1].page_end, end])
            else:
                drafts.append(draft)
    return [Chunk(i, d.text, d.headings, d.page_start, d.page_end) for i, d in enumerate(drafts)]


def _can_join(current: _Draft, following: _Draft) -> bool:
    """Join neighbouring sections that are closely related and small enough together."""
    a, b = current.parts[-1][0], following.parts[0][0]
    shared = _shared_headings([a, b])
    # Sister sections, or a section and its own sub-section. Not distant parts of a document.
    related = len(shared) >= max(len(a), len(b)) - 1
    together = _Draft(current.parts + following.parts, None, None)
    return related and estimate_tokens(together.text) <= TARGET_TOKENS


def _shared_headings(all_headings: list[tuple[str, ...]]) -> tuple[str, ...]:
    shared: list[str] = []
    for level in zip(*all_headings, strict=False):
        if len(set(level)) > 1:
            break
        shared.append(level[0])
    return tuple(shared)


def _last_page(pages: list[int | None]) -> int | None:
    return max((page for page in pages if page is not None), default=None)


def _pack_section(blocks: list[Block]) -> Iterator[_Piece]:
    """Fill passages with whole blocks, in order, up to the target size."""
    parts: list[_Piece] = []
    size = 0
    for block in blocks:
        for start, end, text in _fit(block):
            if parts and size + estimate_tokens(text) > TARGET_TOKENS:
                yield _join(parts)
                parts, size = [], 0
            parts.append((start, end, text))
            size += estimate_tokens(text)
    if parts:
        yield _join(parts)


def _join(parts: list[_Piece]) -> _Piece:
    return (
        parts[0][0],
        _last_page([end for _, end, _ in parts]),
        "\n\n".join(t for _, _, t in parts),
    )


def _fit(block: Block) -> list[_Piece]:
    """Cut a block that is too big for one passage."""
    if block.kind == "table":
        if estimate_tokens(block.text) <= MAX_TABLE_TOKENS:
            pieces = [block.text]
        else:
            pieces = _split_table(block.text)
    elif estimate_tokens(block.text) <= TARGET_TOKENS:
        pieces = [block.text]
    else:
        pieces = _split_text(block.text)
    # A cut block keeps its whole page range: we don't know which page each piece is on.
    return [(block.page_start, block.page_end, piece) for piece in pieces]


def _split_table(table: str) -> list[str]:
    """Groups of rows, each repeating the header so the columns still make sense."""
    lines = table.splitlines()
    header, rows = lines[:2], lines[2:]
    header_size = estimate_tokens("\n".join(header))
    if header_size > MAX_TABLE_TOKENS // 2:
        # Too long to repeat, so it isn't really a header.
        header, rows, header_size = [], lines, 0
    groups: list[list[str]] = [[]]
    budget = TARGET_TOKENS - header_size
    # A row is only cut if it couldn't fit even in a passage of its own.
    room = MAX_TABLE_TOKENS - header_size
    for row in chain.from_iterable(_split_words(whole, room) for whole in rows):
        if groups[-1] and estimate_tokens("\n".join([*groups[-1], row])) > budget:
            groups.append([])
        groups[-1].append(row)
    return ["\n".join([*header, *group]) for group in groups]


def _split_text(text: str) -> list[str]:
    """Cut at sentence ends, or at spaces for a sentence longer than a whole passage."""
    pieces: list[str] = []
    current = ""
    for sentence in SENTENCE_END.split(text):
        for unit in _split_words(sentence):
            # Chinese and Japanese sentences follow each other without a space.
            joined = current + _separator(current) + unit if current else unit
            if current and estimate_tokens(joined) > TARGET_TOKENS:
                pieces.append(current)
                current = unit
            else:
                current = joined
    if current:
        pieces.append(current)
    return pieces


def _separator(text: str) -> str:
    return "" if text.endswith(("\u3002", "\uff01", "\uff1f")) else " "


def _split_words(sentence: str, max_tokens: int = TARGET_TOKENS) -> list[str]:
    if estimate_tokens(sentence) <= max_tokens:
        return [sentence]
    if estimate_tokens(sentence) > len(sentence) // 2:
        # Mostly Chinese, Japanese or Korean: no spaces to cut at, so cut between characters.
        return _slices(sentence, max_tokens)
    limit = max_tokens * CHARS_PER_TOKEN
    pieces, current = [], ""
    # A "word" longer than a passage is something like encoded data. It is cut anywhere.
    words = chain.from_iterable(_slices(whole, limit) for whole in sentence.split(" "))
    for word in words:
        if current and len(current) + 1 + len(word) > limit:
            pieces.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    return [*pieces, current] if current else pieces


def _slices(text: str, length: int) -> list[str]:
    return [text[i : i + length] for i in range(0, len(text), length)] or [text]
