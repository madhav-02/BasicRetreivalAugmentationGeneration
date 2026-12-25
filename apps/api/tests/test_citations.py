import pytest

from app.generation.citations import Citation, CitationStream, CitedAnswer, resolve_citations
from tests.test_answer import hit

PASSAGES = [hit(f"Passage {n}.", page=n) for n in range(1, 9)]


def resolve(text: str) -> CitedAnswer:
    return resolve_citations(text, PASSAGES)


def cited_pages(answer: CitedAnswer) -> list[tuple[int, int | None]]:
    return [(c.number, c.passage.page_start) for c in answer.citations]


def test_citations_are_renumbered_in_order_of_appearance() -> None:
    answer = resolve("Leave is 25 days [6]. Taxis cost $45 [2]. Leave carries over [6].")
    assert answer.text == "Leave is 25 days [1]. Taxis cost $45 [2]. Leave carries over [1]."
    assert cited_pages(answer) == [(1, 6), (2, 2)]
    assert answer.invalid == []


def test_each_citation_links_to_its_passage() -> None:
    [citation] = resolve("Yes [3].").citations
    assert citation == Citation(1, PASSAGES[2])


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Both say so [4][2].", "Both say so [1][2]."),
        ("Both say so [4] [2].", "Both say so [1][2]."),
        ("Both say so [4, 2].", "Both say so [1][2]."),
        ("All say so [2-4].", "All say so [1][2][3]."),
        ("All say so [2\u20134].", "All say so [1][2][3]."),
        ("Said twice [5][5].", "Said twice [1]."),
        ("Spaced out [ 7 ].", "Spaced out [1]."),
    ],
)
def test_marker_styles_small_models_use(text: str, expected: str) -> None:
    assert resolve(text).text == expected


def test_citations_to_missing_passages_are_removed() -> None:
    answer = resolve("Leave is 25 days [9]. Taxis cost $45 [2][0][12].")
    assert answer.text == "Leave is 25 days. Taxis cost $45 [1]."
    assert cited_pages(answer) == [(1, 2)]
    assert answer.invalid == [9, 0, 12]


def test_removing_a_marker_mid_sentence_keeps_spacing() -> None:
    assert resolve("Leave [9] is 25 days [1].").text == "Leave is 25 days [1]."


def test_spaces_that_have_nothing_to_do_with_a_marker_are_kept() -> None:
    text = "Use a .pdf file of about .5 MB [1]."
    assert resolve(text).text == text


def test_years_and_ordinary_brackets_are_left_alone() -> None:
    text = "The 2019 manual [2024 edition] says so [1]."
    assert resolve(text).text == "The 2019 manual [2024 edition] says so [1]."
    assert resolve("Version [2024] notes.").text == "Version [2024] notes."


def test_huge_range_is_not_expanded() -> None:
    answer = resolve("Everything [1-500].")
    assert cited_pages(answer) == [(1, 1)]
    assert answer.invalid == [500]


def test_answer_without_citations_is_unchanged() -> None:
    text = "I couldn't find the answer to that in your documents."
    assert resolve(text) == CitedAnswer(text, [], [])


def test_line_breaks_are_kept() -> None:
    answer = resolve("First point [1].\n\nSecond point [2].")
    assert answer.text == "First point [1].\n\nSecond point [2]."


def stream(pieces: list[str]) -> tuple[list[str], CitedAnswer]:
    """Feeds pieces in order. Returns what was shown after each, and the final answer."""
    citations = CitationStream(PASSAGES)
    shown = [citations.feed(piece) for piece in pieces]
    tail, final = citations.finish()
    return [*shown, tail], final


ANSWER = "Leave is 25 days [6]. Taxis cost $45 [2][9]. Leave carries over [6, 2]."


@pytest.mark.parametrize("size", [1, 2, 3, 5, 8, 100])
def test_streamed_text_matches_the_final_answer_however_it_is_split(size: int) -> None:
    pieces = [ANSWER[i : i + size] for i in range(0, len(ANSWER), size)]
    shown, final = stream(pieces)
    assert "".join(shown) == "Leave is 25 days [1]. Taxis cost $45 [2]. Leave carries over [1][2]."
    assert final == resolve(ANSWER)


def test_unfinished_marker_is_held_back_until_it_closes() -> None:
    shown, _ = stream(["Leave is 25 days [", "6", "]."])
    assert shown == ["Leave is 25 days ", "", "[1].", ""]


def test_a_lone_bracket_is_not_held_forever() -> None:
    long_tail = "x" * CitationStream.HOLD_CHARS
    shown, _ = stream(["See [note", f" {long_tail}"])
    assert shown[0] == "See "
    assert shown[1] == f"[note {long_tail}"


def test_unfinished_marker_at_the_end_is_released() -> None:
    shown, final = stream(["Cut off mid [2"])
    assert "".join(shown) == "Cut off mid [2"
    assert final.text == "Cut off mid [2"
