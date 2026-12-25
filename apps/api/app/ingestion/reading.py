"""Reads any supported file into an ordered list of text blocks.

PDFs have pages. Word, Markdown and text files don't, at least none that everyone would
see the same, so their blocks are placed by section title alone.

To see what was read from a file: python -m app.ingestion.reading some-file
"""

import re
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Literal

from app.ingestion.parsing import (
    MAX_HEADING_LENGTH,
    Block,
    ParsedDocument,
    ParsingError,
    check_text_length,
    parse_pdf,
    word_to_markdown,
)
from app.text import storable

# Settings some tools keep at the top of a Markdown file, between two lines of dashes.
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---(?:\n|\Z)", re.DOTALL)


def parse_document(path: Path) -> ParsedDocument:
    """Reads a stored file. Its extension says what kind it is."""
    pages: int | None = None
    blocks: Sequence[Block]
    match path.suffix:
        case ".pdf":
            pdf = parse_pdf(path)
            pages, blocks = pdf.page_count, pdf.blocks
        case ".docx":
            blocks = read_markdown(check_text_length(word_to_markdown(path)))
        case ".md":
            blocks = read_markdown(check_text_length(decode(path.read_bytes())))
        case ".txt":
            blocks = read_text(check_text_length(decode(path.read_bytes())))
        case other:
            raise ValueError(f"No reader for {other} files")
    cleaned = tuple(b for b in map(_storable, blocks) if b.text)
    if not cleaned:
        raise ParsingError("No text found in this file")
    return ParsedDocument(pages, cleaned)


def _storable(block: Block) -> Block:
    headings = tuple(storable(h) for h in block.headings)
    return replace(block, text=storable(block.text).strip(), headings=headings)


def decode(data: bytes) -> str:
    """Text files don't say how they are encoded. Nearly all are UTF-8; older Windows files
    are UTF-16, which starts with a marker, or Windows-1252."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", errors="replace")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
    # The database can't store the zero character.
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")


def read_text(text: str) -> list[Block]:
    """Paragraphs, separated by blank lines."""
    return [_block("text", part) for part in re.split(r"\n\s*\n", text) if part.strip()]


def read_markdown(text: str) -> list[Block]:
    """Paragraphs, list items, tables and code, as they were written, under their headings."""
    # Imported here because only the worker has it, like Docling.
    from markdown_it import MarkdownIt

    blocks: list[Block] = []
    if front_matter := FRONT_MATTER.match(text):
        blocks += read_text(front_matter[1])
        text = text[front_matter.end() :]

    lines = text.split("\n")
    headings: dict[int, str] = {}  # level -> title of the section we are inside
    tokens = MarkdownIt("commonmark").enable("table").parse(text)
    for index, token in enumerate(tokens):
        # Lists are read item by item, everything else as a whole.
        is_list = token.type in ("bullet_list_open", "ordered_list_open")
        is_item = token.type == "list_item_open" and token.level == 1
        if token.map is None or not (is_item or (token.level == 0 and not is_list)):
            continue
        source = "\n".join(lines[token.map[0] : token.map[1]]).strip("\n")
        if token.type == "heading_open":
            title = "".join(
                child.content
                for child in tokens[index + 1].children or []
                if child.type in ("text", "code_inline")
            ).strip()
            if len(title) <= MAX_HEADING_LENGTH:
                level = int(token.tag[1:])
                headings = {k: v for k, v in headings.items() if k < level}
                if title:
                    headings[level] = title
                continue
        if token.type == "hr" or not source.strip() or source.lstrip().startswith("<!--"):
            continue
        kind: Literal["text", "table"] = "table" if token.type == "table_open" else "text"
        blocks.append(_block(kind, source, tuple(headings[k] for k in sorted(headings))))
    return blocks


def _block(kind: Literal["text", "table"], text: str, headings: tuple[str, ...] = ()) -> Block:
    return Block(kind, text.strip(), headings, page_start=None, page_end=None)


def main() -> None:
    parsed = parse_document(Path(sys.argv[1]))
    print(f"{parsed.page_count or 'No'} pages, {len(parsed.blocks)} blocks")
    print(f"Pages without text: {parsed.pages_without_text or 'none'}")
    for block in parsed.blocks:
        pages = f"p{block.page_start}-{block.page_end} " if block.page_start else ""
        print(f"\n[{pages}{block.kind}] {' > '.join(block.headings)}\n{block.text}")


if __name__ == "__main__":
    main()
