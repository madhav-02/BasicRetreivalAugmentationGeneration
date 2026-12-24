"""Draws one page of a PDF as an image, with a passage highlighted.

PDFs come from anywhere, and a broken one can crash the library that reads it. So each page
is drawn in a process of its own: if that crashes or gets stuck, the app isn't affected.

To draw one by hand: python -m app.pages file.pdf 4 < passage.txt > page.png
"""

import asyncio
import sys
from pathlib import Path

import pypdfium2
from PIL import Image, ImageChops, ImageDraw

TIMEOUT_SECONDS = 15
# Twice the PDF's own size, so text is sharp. Huge pages, such as posters, are drawn smaller.
SCALE = 2.0
MAX_SIDE = 2400

HIGHLIGHT = (255, 235, 120)

# Shorter text could match something unrelated on the page. A whole passage is less likely to
# than a piece of one. Counted in letters and digits.
MIN_PASSAGE = 6
MIN_PIECE = 12

NO_SUCH_PAGE = 3  # the exit status that says so


class PageNotFoundError(Exception):
    pass


class PageError(Exception):
    """The page couldn't be drawn."""


async def draw_page(path: Path, page: int, passage: str = "") -> bytes:
    """Page `page`, counted from 1, as a PNG. Any part of `passage` on it is highlighted."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "app.pages",
        str(path),
        str(page),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            image, _ = await process.communicate(passage.encode())
    except TimeoutError:
        raise PageError("Drawing the page took too long") from None
    finally:
        # Also when the browser goes away, which cancels this.
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode == NO_SUCH_PAGE:
        raise PageNotFoundError
    if process.returncode != 0:
        raise PageError(f"Drawing the page failed (status {process.returncode})")
    return image


def _plain(text: str) -> tuple[str, list[int]]:
    """Only the letters and digits, and where each was. Layout differs between the PDF and
    the stored passage: line breaks, hyphens, table lines and Markdown symbols."""
    kept = [(c.lower(), n) for n, c in enumerate(text) if c.isalnum() and len(c.lower()) == 1]
    return "".join(c for c, _ in kept), [n for _, n in kept]


def find_passage(page_text: str, passage: str) -> list[tuple[int, int]]:
    """Where parts of `passage` are in `page_text`, as (start, length).

    The whole passage often isn't there in one piece: it may continue on the next page, or
    be a table that was read in another order. So it is looked for as a whole, then line by
    line, then cell by cell.
    """
    plain, places = _plain(page_text)
    found: list[tuple[int, int]] = []

    def look_for(piece: str, shortest: int = MIN_PIECE) -> bool:
        wanted, _ = _plain(piece)
        start = plain.find(wanted) if len(wanted) >= shortest else -1
        if start == -1:
            return False
        first, last = places[start], places[start + len(wanted) - 1]
        found.append((first, last - first + 1))
        return True

    if look_for(passage, MIN_PASSAGE):
        return found
    for line in passage.splitlines():
        if look_for(line):
            continue
        for part in line.split("|") if "|" in line else line.split(". "):
            look_for(part)
    return found


def _draw(path: str, number: int, passage: str) -> Image.Image:
    with pypdfium2.PdfDocument(path) as pdf:
        if not 1 <= number <= len(pdf):
            raise PageNotFoundError
        page = pdf[number - 1]
        scale = min(SCALE, MAX_SIDE / max(page.get_size()))
        bitmap = page.render(scale=scale)
        image: Image.Image = bitmap.to_pil().convert("RGB")
        text_page = page.get_textpage()
        marks = Image.new("RGB", image.size, "white")
        pen = ImageDraw.Draw(marks)
        convert = bitmap.get_posconv(page)
        for start, length in find_passage(text_page.get_text_range(), passage):
            for n in range(text_page.count_rects(start, length)):
                left, bottom, right, top = text_page.get_rect(n)
                x1, y1 = convert.to_bitmap(left, top)
                x2, y2 = convert.to_bitmap(right, bottom)
                box = (min(x1, x2) - 1, min(y1, y2) - 1, max(x1, x2) + 1, max(y1, y2) + 1)
                pen.rectangle(box, fill=HIGHLIGHT)
        # Multiplying keeps dark text dark, like a real highlighter.
        return ImageChops.multiply(image, marks)


def _main() -> None:
    path, number = sys.argv[1:]
    try:
        image = _draw(path, int(number), sys.stdin.read())
    except PageNotFoundError:
        sys.exit(NO_SUCH_PAGE)
    image.save(sys.stdout.buffer, "PNG")


if __name__ == "__main__":
    _main()
