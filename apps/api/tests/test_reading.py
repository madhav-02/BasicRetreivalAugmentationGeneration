import zipfile
from pathlib import Path

import docx
import pypdfium2
import pytest

from app.ingestion import parsing, reading
from app.ingestion.chunking import chunk_blocks
from app.ingestion.parsing import Block, ParsedDocument, ParsingError
from app.ingestion.reading import decode, parse_document, read_markdown, read_text
from app.settings import get_settings

MARKDOWN = """---
owner: Finance
---
# Travel policy

Applies to **all** staff.

## Expenses `2026`

- Taxis up to $45
- Meals
  - Lunch $20

<!-- draft -->

| City | Limit |
|------|-------|
| Rome | $150 |

```
# not a heading
```

# Leave

25 days.
"""


def test_markdown_keeps_its_structure() -> None:
    expenses = ("Travel policy", "Expenses 2026")
    assert [(b.kind, b.headings, b.text) for b in read_markdown(MARKDOWN)] == [
        ("text", (), "owner: Finance"),
        ("text", ("Travel policy",), "Applies to **all** staff."),
        ("text", expenses, "- Taxis up to $45"),
        ("text", expenses, "- Meals\n  - Lunch $20"),
        ("table", expenses, "| City | Limit |\n|------|-------|\n| Rome | $150 |"),
        ("text", expenses, "```\n# not a heading\n```"),
        ("text", ("Leave",), "25 days."),
    ]


def test_characters_the_database_refuses_are_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    blocks = (
        Block("text", "25\x00 days\ud800", ("Lea\x00ve",), 1, 1),
        Block("text", "\x00", ("Leave",), 1, 1),
    )
    monkeypatch.setattr(reading, "parse_pdf", lambda path: ParsedDocument(2, blocks))
    parsed = parse_document(Path("handbook.pdf"))
    assert parsed == ParsedDocument(2, (Block("text", "25 days", ("Leave",), 1, 1),))


def test_text_is_read_by_paragraph() -> None:
    blocks = read_text("First line\nsecond line\n \n\n# Not a heading\n")
    assert [b.text for b in blocks] == ["First line\nsecond line", "# Not a heading"]
    assert {(b.headings, b.page_start, b.page_end) for b in blocks} == {((), None, None)}


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_text_encodings(encoding: str) -> None:
    assert decode("Größe\r\n£5".encode(encoding)) == "Größe\n£5"


def test_word_file(tmp_path: Path) -> None:
    document = docx.Document()
    document.add_heading("Expenses", 1)
    paragraph = document.add_paragraph("Taxis are paid up to ")
    paragraph.add_run("$45").bold = True
    paragraph.add_run(" a_day.")
    document.add_heading("Hotels", 2)
    document.add_paragraph("Rooms in Rome", style="List Bullet")
    table = document.add_table(rows=2, cols=2)
    for cell, text in zip(table._cells, ("City", "Limit", "Rome", "$150"), strict=True):
        cell.text = text
    path = tmp_path / "policy.docx"
    document.save(str(path))

    parsed = parse_document(path)
    assert (parsed.page_count, parsed.pages_without_text) == (None, [])
    first, item, limits = parsed.blocks
    assert (first.headings, first.text) == (("Expenses",), "Taxis are paid up to **$45** a_day.")
    assert (item.headings, item.text) == (("Expenses", "Hotels"), "- Rooms in Rome")
    assert limits.kind == "table"
    assert "$150" in limits.text

    [chunk] = chunk_blocks(parsed.blocks)
    assert (chunk.headings, chunk.page_start, chunk.page_end) == (("Expenses",), None, None)


def test_unusable_files_give_a_reason(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    blank = tmp_path / "blank.txt"
    blank.write_text(" \n\n ")
    with pytest.raises(ParsingError, match="No text found"):
        parse_document(blank)

    damaged = tmp_path / "damaged.docx"
    damaged.write_bytes(b"PK\x03\x04 nonsense")
    with pytest.raises(ParsingError, match="damaged"):
        parse_document(damaged)

    other = tmp_path / "other.docx"
    with zipfile.ZipFile(other, "w") as archive:
        archive.writestr("hello.txt", "not a Word file")
    with pytest.raises(ParsingError, match="could not be read"):
        parse_document(other)

    monkeypatch.setattr(parsing, "MAX_UNPACKED_BYTES", 5)
    with pytest.raises(ParsingError, match="too large"):
        parse_document(other)


def blank_pdf(path: Path, pages: int) -> Path:
    with pypdfium2.PdfDocument.new() as pdf:
        for _ in range(pages):
            pdf.new_page(100, 100)
        pdf.save(path)
    return path


@pytest.fixture
def three_pages_at_most(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "max_pages", 3)


@pytest.mark.usefixtures("three_pages_at_most")
def test_a_long_pdf_is_refused_without_reading_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected(path: Path, kind: str) -> None:
        pytest.fail("read the PDF")

    monkeypatch.setattr(parsing, "_convert", unexpected)
    with pytest.raises(ParsingError, match=r"has 4 pages, and the limit is 3\. Split it"):
        parse_document(blank_pdf(tmp_path / "long.pdf", 4))
    parsing.check_page_count(blank_pdf(tmp_path / "fits.pdf", 3))


@pytest.mark.usefixtures("three_pages_at_most")
@pytest.mark.parametrize("name", ["long.txt", "long.md", "long.docx"])
def test_a_file_without_pages_is_limited_by_its_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    path = tmp_path / name
    fits = "x" * 3 * parsing.CHARS_PER_PAGE
    monkeypatch.setattr("app.ingestion.reading.word_to_markdown", Path.read_text)
    path.write_text(fits)
    assert parse_document(path).blocks[0].text == fits
    path.write_text(fits + "x")
    with pytest.raises(ParsingError, match="about 4 pages of text, and the limit is 3"):
        parse_document(path)
