from pathlib import Path

import pypdfium2
import pytest
from docling_core.types.doc import BoundingBox, DocItemLabel, DoclingDocument, ProvenanceItem
from fpdf import FPDF
from fpdf.enums import AccessPermission

from app.ingestion.parsing import ParsedDocument, ParsingError, _blocks, parse_pdf

# Three pages: sections with sub-sections, a table, repeated headers and footers, and a
# last page with nothing else on it. `make check-worker` reads it inside the container.
HANDBOOK = Path(__file__).parent / "fixtures" / "handbook.pdf"


@pytest.fixture(scope="module")
def parsed() -> ParsedDocument:
    return parse_pdf(HANDBOOK)


def test_text_keeps_its_section_and_page(parsed: ParsedDocument) -> None:
    leave = next(b for b in parsed.blocks if "25 days" in b.text)
    assert leave.headings == ("1 Leave", "1.1 Annual leave")
    assert (leave.page_start, leave.page_end) == (1, 1)

    claims = next(b for b in parsed.blocks if "EX-204" in b.text)
    assert claims.headings == ("2 Expenses",)
    assert claims.page_start == 2


def test_table_rows_stay_together(parsed: ParsedDocument) -> None:
    (table,) = [b for b in parsed.blocks if b.kind == "table"]
    rows = [[c.strip() for c in line.strip("|").split("|")] for line in table.text.splitlines()]
    assert ["Category", "Daily limit", "Receipt needed"] in rows
    assert ["Hotel", "$180", "Yes"] in rows


def test_page_headers_and_footers_are_left_out(parsed: ParsedDocument) -> None:
    everything = " ".join(b.text for b in parsed.blocks)
    assert "Confidential" not in everything
    assert "Page 2" not in everything


def test_pages_without_text_are_reported(parsed: ParsedDocument) -> None:
    assert parsed.page_count == 3
    assert parsed.pages_without_text == [3]


def scan_of(source: Path, target: Path, rotation: int = 0) -> None:
    """The pages of `source` as pictures, which is all a scanner gives."""
    with pypdfium2.PdfDocument(source) as pdf:
        pages = [
            page.render(scale=200 / 72, rotation=rotation, grayscale=True).to_pil() for page in pdf
        ]
    pages[0].save(target, "PDF", save_all=True, append_images=pages[1:], resolution=200)


@pytest.mark.parametrize("rotation", [0, 90])
def test_scan_is_read(tmp_path: Path, rotation: int) -> None:
    scan_of(HANDBOOK, tmp_path / "scan.pdf", rotation)
    parsed = parse_pdf(tmp_path / "scan.pdf")
    assert any("25 days" in b.text and b.page_start == 1 for b in parsed.blocks)
    assert any("EX-204" in b.text and b.page_start == 2 for b in parsed.blocks)


def test_page_without_anything_to_read_is_explained(tmp_path: Path) -> None:
    pdf = FPDF()
    pdf.add_page()
    pdf.rect(20, 20, 100, 100, style="F")
    pdf.output(str(tmp_path / "scan.pdf"))
    with pytest.raises(ParsingError, match="No text found"):
        parse_pdf(tmp_path / "scan.pdf")


def test_damaged_pdf_is_explained(tmp_path: Path) -> None:
    (tmp_path / "bad.pdf").write_bytes(b"%PDF-1.7\nnot really a pdf")
    with pytest.raises(ParsingError, match="could not be read"):
        parse_pdf(tmp_path / "bad.pdf")


def test_password_protected_pdf_is_explained(tmp_path: Path) -> None:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_encryption(
        owner_password="owner", user_password="secret", permissions=AccessPermission.none()
    )
    pdf.output(str(tmp_path / "locked.pdf"))
    with pytest.raises(ParsingError, match="password protected"):
        parse_pdf(tmp_path / "locked.pdf")


def test_paragraph_mistaken_for_a_heading_is_kept_as_text() -> None:
    document = DoclingDocument(name="test")
    source = ProvenanceItem(page_no=1, bbox=BoundingBox(l=0, t=0, r=1, b=1), charspan=(0, 1))
    paragraph = "Claims must be submitted within 30 days. " * 10
    document.add_heading("Expenses", level=1, prov=source)
    document.add_heading(paragraph, level=2, prov=source)
    document.add_text(DocItemLabel.TEXT, "Use form EX-204.", prov=source)

    first, second = _blocks(document)

    assert (first.text, first.headings) == (paragraph.strip(), ("Expenses",))
    assert (second.text, second.headings) == ("Use form EX-204.", ("Expenses",))
