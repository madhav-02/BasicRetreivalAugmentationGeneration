"""Reads PDF and Word files with Docling.

Only this file knows about Docling. The rest of the app uses ParsedDocument, so the
reader can be replaced without touching anything else.
"""

import logging
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pypdfium2

from app.settings import get_settings

if TYPE_CHECKING:
    # Loading Docling takes seconds, so it is imported only when a file is read.
    from docling.datamodel.pipeline_options import RapidOcrOptions
    from docling.document_converter import DocumentConverter
    from docling_core.types.doc import DoclingDocument

logger = logging.getLogger(__name__)

# Longer than this is a paragraph that the layout model mistook for a heading.
MAX_HEADING_LENGTH = 200

# A Word file is a zip archive, and a tiny one can be made to unpack into something huge.
MAX_UNPACKED_BYTES = 500 * 1024 * 1024

# How much text counts as a page in files without pages. Dense printed pages have this much.
CHARS_PER_PAGE = 5000


class ParsingError(Exception):
    """The file can't be used. The message is written for the user."""


@dataclass(frozen=True)
class Block:
    kind: Literal["text", "table"]
    text: str  # tables are Markdown
    headings: tuple[str, ...]  # section titles above this block, outermost first
    page_start: int | None  # empty for files without pages
    page_end: int | None


@dataclass(frozen=True)
class ParsedDocument:
    page_count: int | None  # empty for files without pages
    blocks: tuple[Block, ...]

    @property
    def pages_without_text(self) -> list[int]:
        """Pages that gave no text: blank, or pictures with nothing readable on them."""
        covered = {
            page
            for b in self.blocks
            if b.page_start is not None and b.page_end is not None
            for page in range(b.page_start, b.page_end + 1)
        }
        return [p for p in range(1, (self.page_count or 0) + 1) if p not in covered]


def _ocr_options() -> "RapidOcrOptions":
    """Text recognition for scans. Only pictures and areas without text of their own are read
    this way, so ordinary pages keep the exact text the PDF has."""
    import rapidocr
    from docling.datamodel.pipeline_options import RapidOcrOptions

    # The models come inside the package. Naming them stops Docling looking for a download.
    models = Path(rapidocr.__file__).parent / "models"
    return RapidOcrOptions(
        det_model_path=str(models / "PP-OCRv6_det_small.onnx"),
        cls_model_path=str(models / "ch_ppocr_mobile_v2.0_cls_mobile.onnx"),
        rec_model_path=str(models / "PP-OCRv6_rec_small.onnx"),
        detect_orientation=True,  # pages that were scanned sideways
    )


@lru_cache
def _converter() -> "DocumentConverter":
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(
        do_ocr=True, ocr_options=_ocr_options(), artifacts_path=get_settings().docling_models_dir
    )
    options.heading_hierarchy_options.enabled = True
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF, InputFormat.DOCX],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
    )


def _convert(path: Path, kind: str) -> "DoclingDocument":
    from docling.datamodel.base_models import ConversionStatus
    from docling.exceptions import ConversionError

    try:
        result = _converter().convert(path, raises_on_error=False)
    except ConversionError as error:
        raise ParsingError(f"This {kind} could not be read") from error
    if result.status is not ConversionStatus.SUCCESS:
        # A partly read document would give confident answers with pages missing.
        details = "; ".join(e.error_message for e in result.errors)
        # Not the details, which could quote the document.
        parts = sorted({e.module_name for e in result.errors})
        logger.error("Docling returned %s in %s", result.status.value, ", ".join(parts))
        if "password" in details.lower():
            raise ParsingError(
                f"This {kind} is password protected. Remove the password and try again"
            )
        raise ParsingError(f"This {kind} could not be read completely. It may be damaged")
    return result.document


def check_page_count(path: Path) -> None:
    """Quick, unlike reading the pages, so a PDF that is too long is refused at once."""
    try:
        with pypdfium2.PdfDocument(path) as pdf:
            pages = len(pdf)
    except pypdfium2.PdfiumError:
        return  # damaged or password protected, which reading it explains
    limit = get_settings().max_pages
    if pages > limit:
        raise ParsingError(
            f"This PDF has {pages:,} pages, and the limit is {limit:,}. "
            "Split it into smaller files and upload those"
        )


def check_text_length(text: str) -> str:
    """The same limit for files without pages. Returns the text."""
    limit = get_settings().max_pages
    if len(text) > limit * CHARS_PER_PAGE:
        pages = -(-len(text) // CHARS_PER_PAGE)
        raise ParsingError(
            f"This file has about {pages:,} pages of text, and the limit is {limit:,}. "
            "Split it into smaller files and upload those"
        )
    return text


def parse_pdf(path: Path) -> ParsedDocument:
    check_page_count(path)
    document = _convert(path, "PDF")
    parsed = ParsedDocument(page_count=len(document.pages), blocks=tuple(_blocks(document)))
    if not parsed.blocks:
        raise ParsingError(
            "No text found. If this is a scan, it may be too faint or blurred to read"
        )
    if parsed.pages_without_text:
        logger.warning("No text on pages %s", parsed.pages_without_text)
    return parsed


def word_to_markdown(path: Path) -> str:
    """The text of a Word file. Markdown keeps its headings, lists and tables."""
    try:
        with zipfile.ZipFile(path) as archive:
            unpacked = sum(entry.file_size for entry in archive.infolist())
    except zipfile.BadZipFile as error:
        raise ParsingError("This Word file could not be read. It may be damaged") from error
    if unpacked > MAX_UNPACKED_BYTES:
        raise ParsingError("This Word file is too large once unpacked")
    return _convert(path, "Word file").export_to_markdown(
        escape_html=False, escape_underscores=False, image_placeholder=""
    )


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
