import zipfile
from pathlib import Path

import docx
import pytest

from app.ingestion import parsing
from app.ingestion.chunking import chunk_blocks
from app.ingestion.parsing import ParsingError
from app.ingestion.reading import decode, parse_document, read_markdown, read_text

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
