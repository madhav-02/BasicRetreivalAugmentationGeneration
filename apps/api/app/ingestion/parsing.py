"""Reads a PDF into an ordered list of text blocks.

Only this file knows about Docling. The rest of the app uses ParsedDocument, so the
PDF reader can be replaced without touching anything else.

To see what was read from a file: python -m app.ingestion.parsing some.pdf
"""

import logging
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from app.settings import get_settings

if TYPE_CHECKING:
    # Loading Docling takes seconds, so it is imported only when a PDF is read.
    from docling.document_converter import DocumentConverter
    from docling_core.types.doc import DoclingDocument

logger = logging.getLogger(__name__)

# Longer than this is a paragraph that the layout model mistook for a heading.
MAX_HEADING_LENGTH = 200


class ParsingError(Exception):
    """The PDF can't be used. The message is written for the user."""


@dataclass(frozen=True)
class Block:
    kind: Literal["text", "table"]
    text: str  # tables are Markdown
    headings: tuple[str, ...]  # section titles above this block, outermost first
    page_start: int
    page_end: int


@dataclass(frozen=True)
class ParsedDocument:
    page_count: int
    blocks: tuple[Block, ...]

    @property
    def pages_without_text(self) -> list[int]:
        """Pages that gave no text: blank, or scanned images."""
        covered = {p for b in self.blocks for p in range(b.page_start, b.page_end + 1)}
        return [p for p in range(1, self.page_count + 1) if p not in covered]


@lru_cache
def _converter() -> "DocumentConverter":
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(do_ocr=False, artifacts_path=get_settings().docling_models_dir)
    options.heading_hierarchy_options.enabled = True
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
    )


def parse_pdf(path: Path) -> ParsedDocument:
    from docling.datamodel.base_models import ConversionStatus
    from docling.exceptions import ConversionError

    try:
        result = _converter().convert(path, raises_on_error=False)
    except ConversionError as error:
        raise ParsingError("This PDF could not be read") from error
    if result.status is not ConversionStatus.SUCCESS:
        # A partly read document would give confident answers with pages missing.
        details = "; ".join(e.error_message for e in result.errors)
        logger.error("Docling returned %s: %s", result.status.value, details)
        if "password" in details.lower():
            raise ParsingError("This PDF is password protected. Remove the password and try again")
        raise ParsingError("This PDF could not be read completely. It may be damaged")

    parsed = ParsedDocument(
        page_count=len(result.document.pages), blocks=tuple(_blocks(result.document))
    )
    if not parsed.blocks:
        raise ParsingError("No text found. Scanned PDFs are not supported yet")
    if parsed.pages_without_text:
        logger.warning("No text on pages %s", parsed.pages_without_text)
    return parsed


def _blocks(document: "DoclingDocument") -> list[Block]:
    from docling_core.types.doc import (
        ListItem,
        SectionHeaderItem,
        TableItem,
        TextItem,
        TitleItem,
    )

    blocks: list[Block] = []
    headings: dict[int, str] = {}  # level -> title of the section we are inside

    # Page headers and footers are left out by iterate_items.
    for item, _ in document.iterate_items():
        kind: Literal["text", "table"] = "text"
        if isinstance(item, TitleItem | SectionHeaderItem) and len(item.text) <= MAX_HEADING_LENGTH:
            level = 0 if isinstance(item, TitleItem) else item.level
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = item.text.strip()
            continue
        if isinstance(item, TableItem):
            kind, text = "table", item.export_to_markdown(document)
        elif isinstance(item, ListItem):
            text = f"{item.marker or '-'} {item.text}"
        elif isinstance(item, TextItem):
            text = item.text or item.orig  # formulas may only have the original text
        else:
            continue
        pages = [source.page_no for source in item.prov]
        if not text.strip() or not pages:
            continue
        blocks.append(
            Block(
                kind=kind,
                text=text.strip(),
                headings=tuple(headings[k] for k in sorted(headings)),
                page_start=min(pages),
                page_end=max(pages),
            )
        )
    return blocks


def main() -> None:
    parsed = parse_pdf(Path(sys.argv[1]))
    print(f"{parsed.page_count} pages, {len(parsed.blocks)} blocks")
    print(f"Pages without text: {parsed.pages_without_text or 'none'}")
    for block in parsed.blocks:
        pages = f"{block.page_start}-{block.page_end}"
        print(f"\n[p{pages} {block.kind}] {' > '.join(block.headings)}\n{block.text}")


if __name__ == "__main__":
    main()
