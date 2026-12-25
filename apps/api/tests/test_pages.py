import asyncio
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fpdf import FPDF
from PIL import Image
from sqlalchemy import create_engine, text

from app.ingestion.storage import document_path
from app.pages import PageError, PageNotFoundError, draw_page, find_passage
from app.settings import get_settings
from tests.test_answer import ScriptedModel
from tests.test_ask import Use, use
from tests.test_conversations import ask, clean, read
from tests.test_hybrid import QuestionEmbedder
from tests.test_search import EXPENSES, library

__all__ = ["clean", "library", "use"]  # fixtures, used by name


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    document = FPDF()
    document.set_font("Helvetica", size=14)
    for line in ("An introduction", "Taxis up to $45 are paid"):
        document.add_page()
        document.cell(text=line)
    path = tmp_path / "file.pdf"
    document.output(str(path))
    return path


def yellow_pixels(image: bytes) -> int:
    colours = Image.open(io.BytesIO(image)).convert("RGB").getcolors(maxcolors=2**24)
    assert colours
    return sum(count for count, colour in colours if colour == (255, 235, 120))


def test_the_passage_is_highlighted_only_where_it_is(pdf: Path) -> None:
    passage = "Taxis up to **$45** are paid"
    assert yellow_pixels(asyncio.run(draw_page(pdf, 2, passage))) > 100
    assert yellow_pixels(asyncio.run(draw_page(pdf, 1, passage))) == 0
    assert yellow_pixels(asyncio.run(draw_page(pdf, 2, "Something else entirely"))) == 0


@pytest.mark.parametrize("page", [0, 3])
def test_a_page_that_does_not_exist(pdf: Path, page: int) -> None:
    with pytest.raises(PageNotFoundError):
        asyncio.run(draw_page(pdf, page))


def test_a_broken_file_is_an_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.7 nonsense")
    with pytest.raises(PageError):
        asyncio.run(draw_page(broken, 1))


def test_finding_a_passage_despite_a_different_layout() -> None:
    page = "Staff get twenty-\nfive days. Name Amount Taxi fares 45 Hotel rooms 180"

    def found(passage: str) -> list[str]:
        return [page[start : start + length] for start, length in find_passage(page, passage)]

    assert found("- Staff get twenty-five days") == ["Staff get twenty-\nfive days"]
    assert found("| Taxi fares | 45 |\n| Hotel rooms | 180 |") == ["Taxi fares 45 Hotel rooms 180"]
    # The start of the passage is on the page before, so only the rest is here.
    assert found("Written on another page.\nHotel rooms | 180") == ["Hotel rooms 180"]
    assert found("five") == []  # too short to be sure


@pytest.mark.usefixtures("library", "clean")
def test_a_source_opens_at_its_page(
    client: TestClient, use: Use, uploads_dir: Path, pdf: Path
) -> None:
    use(QuestionEmbedder(EXPENSES), ScriptedModel("Up to $45 [1]."))
    saved = ask(client, "Taxis?")
    uploads_dir.mkdir()
    # The test library uses file names as fingerprints.
    document_path(uploads_dir, "handbook.pdf", "pdf").write_bytes(pdf.read_bytes())

    url = f"/conversations/messages/{saved['message_id']}/citations"
    response = client.get(f"{url}/1/pages/2")
    assert (response.status_code, response.headers["content-type"]) == (200, "image/png")
    assert yellow_pixels(response.content) > 100
    assert client.get(f"{url}/1/pages/9").status_code == 404
    assert client.get(f"{url}/2/pages/2").status_code == 404

    [citation] = read(client, saved["conversation_id"])["messages"][0]["citations"]
    file_url = f"/documents/{citation['document_id']}/file"
    assert client.get(file_url).content == pdf.read_bytes()

    plain = client.get(f"/documents/{citation['document_id']}/pages/2")
    assert (plain.status_code, plain.headers["content-type"]) == (200, "image/png")
    assert yellow_pixels(plain.content) == 0
    assert client.get(f"/documents/{citation['document_id']}/pages/9").status_code == 404

    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM documents"))
    engine.dispose()
    assert client.get(f"{url}/1/pages/2").status_code == 404
    assert client.get(file_url).status_code == 404
