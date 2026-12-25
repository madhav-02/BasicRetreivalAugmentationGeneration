import re

from app.ingestion.chunking import (
    MAX_TABLE_TOKENS,
    TARGET_TOKENS,
    Chunk,
    chunk_blocks,
    estimate_tokens,
)
from app.ingestion.parsing import Block

LEAVE = ("Handbook", "1 Leave")
EXPENSES = ("Handbook", "2 Expenses")
ANNUAL = ("Handbook", "1 Leave", "1.1 Annual leave")
SICK = ("Handbook", "1 Leave", "1.2 Sick leave")
MEALS = ("Handbook", "2 Expenses", "2.1 Meals")


def text(content: str, headings: tuple[str, ...] = LEAVE, pages: tuple[int, int] = (1, 1)) -> Block:
    return Block("text", content, headings, *pages)


def sentences(count: int, word: str = "leave") -> str:
    return " ".join(f"Sentence {i} is about {word} policy." for i in range(count))


def table(rows: int) -> Block:
    lines = ["| Item | Limit |", "|---|---|", *(f"| item {i} | ${i} |" for i in range(rows))]
    return Block("table", "\n".join(lines), EXPENSES, 3, 4)


def words(chunks: list[Chunk]) -> list[str]:
    return " ".join(c.text for c in chunks).split()


def test_small_blocks_in_one_section_share_a_chunk() -> None:
    chunks = chunk_blocks([text("First.", pages=(1, 1)), text("Second.", pages=(2, 2))])
    assert [(c.text, c.page_start, c.page_end) for c in chunks] == [("First.\n\nSecond.", 1, 2)]


def test_small_sister_sections_share_a_chunk_with_their_headings_kept() -> None:
    chunks = chunk_blocks([text("Leave.", LEAVE), text("25 days.", ANNUAL), text("Call HR.", SICK)])
    assert [(c.headings, c.text) for c in chunks] == [
        (LEAVE, "Leave.\n\n1.1 Annual leave\n25 days.\n\n1.2 Sick leave\nCall HR.")
    ]


def test_distant_sections_are_not_joined() -> None:
    chunks = chunk_blocks([text("25 days.", ANNUAL), text("$45 a day.", MEALS)])
    assert [c.headings for c in chunks] == [ANNUAL, MEALS]


def test_sections_are_joined_only_while_they_fit() -> None:
    # Each fits on its own (about 300 tokens), but not both together.
    first, second = text(sentences(20), ANNUAL), text(sentences(20), SICK)
    assert estimate_tokens(first.text) < TARGET_TOKENS < 2 * estimate_tokens(first.text)
    chunks = chunk_blocks([first, second])
    assert [c.headings for c in chunks] == [ANNUAL, SICK]
    assert all(estimate_tokens(c.text) <= TARGET_TOKENS for c in chunks)


def test_japanese_is_sized_and_cut_without_spaces() -> None:
    paragraph = "このボタンをクリックすると測定が始まります。" * 200
    chunks = chunk_blocks([text(paragraph)])
    assert len(chunks) > 1
    assert all(estimate_tokens(c.text) <= TARGET_TOKENS for c in chunks)
    assert all(c.text.endswith("。") for c in chunks)
    assert "".join(c.text for c in chunks) == paragraph


def test_chunks_stay_near_the_target_size() -> None:
    blocks = [text(sentences(6)) for _ in range(40)]
    chunks = chunk_blocks(blocks)
    sizes = [estimate_tokens(c.text) for c in chunks]
    assert max(sizes) <= TARGET_TOKENS
    assert min(sizes[:-1]) > TARGET_TOKENS * 0.6  # filled, apart from the last
    assert words(chunks) == " ".join(b.text for b in blocks).split()


def test_long_paragraph_is_cut_at_sentence_ends() -> None:
    paragraph = sentences(200)
    chunks = chunk_blocks([text(paragraph, pages=(4, 5))])
    assert len(chunks) > 1
    assert all(c.text.endswith(".") for c in chunks)
    assert all((c.page_start, c.page_end) == (4, 5) for c in chunks)
    assert words(chunks) == paragraph.split()


def test_sentence_longer_than_a_chunk_is_cut_at_spaces() -> None:
    run_on = " ".join(["word"] * 3000)
    chunks = chunk_blocks([text(run_on)])
    assert all(estimate_tokens(c.text) <= TARGET_TOKENS for c in chunks)
    assert words(chunks) == run_on.split()


def test_table_that_fits_stays_whole() -> None:
    block = table(20)
    assert estimate_tokens(block.text) <= MAX_TABLE_TOKENS
    assert [c.text for c in chunk_blocks([block])] == [block.text]


def test_large_table_is_split_with_its_header_repeated() -> None:
    block = table(400)
    chunks = chunk_blocks([block])
    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.text.startswith("| Item | Limit |\n|---|---|\n")
        assert (chunk.page_start, chunk.page_end) == (3, 4)
    rows = [r for c in chunks for r in c.text.splitlines()[2:]]
    assert rows == block.text.splitlines()[2:]


def test_positions_are_in_reading_order() -> None:
    chunks = chunk_blocks([text(sentences(100)), text("Meals.", MEALS), table(400)])
    assert [c.position for c in chunks] == list(range(len(chunks)))


def test_embedded_text_says_where_the_passage_comes_from() -> None:
    (chunk,) = chunk_blocks([Block("text", "The limit is $45.", EXPENSES, 2, 2)])
    assert chunk.text_to_embed("Staff guide") == (
        "Staff guide > Handbook > 2 Expenses\n\nThe limit is $45."
    )


def test_no_text_is_lost_or_duplicated() -> None:
    # Tables are left out: split tables repeat their header on purpose.
    blocks = [text(sentences(150)), text("Short."), text(sentences(3, "expense"), MEALS)]
    chunks = chunk_blocks(blocks)
    original = re.sub(r"\s+", " ", " ".join(b.text for b in blocks)).split()
    assert words(chunks) == original


def test_decimals_and_abbreviations_are_not_sentence_ends() -> None:
    paragraph = " ".join(["The rate is 3.5 percent, e.g. for staff."] * 200)
    chunks = chunk_blocks([text(paragraph)])
    assert all(c.text.endswith("staff.") for c in chunks)


def test_a_word_longer_than_a_passage_is_cut() -> None:
    chunks = chunk_blocks([text("See " + "A" * 10_000 + " above.")])
    assert max(estimate_tokens(c.text) for c in chunks) <= TARGET_TOKENS
    assert "".join(c.text for c in chunks).count("A") == 10_000


def test_a_table_row_longer_than_a_passage_is_cut() -> None:
    row = "| " + "word " * 10_000 + "| end |"
    chunks = chunk_blocks([Block("table", f"| Item | Limit |\n|---|---|\n{row}", LEAVE, 1, 1)])
    assert max(estimate_tokens(c.text) for c in chunks) <= MAX_TABLE_TOKENS + 1
    assert all(c.text.startswith("| Item | Limit |\n|---|---|\n") for c in chunks)
    assert sum(c.text.count("word") for c in chunks) == 10_000


def test_a_header_too_long_to_repeat_is_kept_once() -> None:
    header = "| " + "name " * 5_000 + "|"
    chunks = chunk_blocks([Block("table", f"{header}\n|---|\n| 1 |\n| 2 |", LEAVE, 1, 1)])
    assert max(estimate_tokens(c.text) for c in chunks) <= MAX_TABLE_TOKENS
    assert sum(c.text.count("name") for c in chunks) == 5_000
