import pytest

from orbit.agent.domain.paging import (
    count_pages,
    cut_page,
    is_past_end,
    word_page_footer,
    word_page_past_end,
)


@pytest.mark.parametrize(("item_count", "pages"), [(0, 0), (1, 1), (20, 1), (21, 2)])
def test_the_page_count_rounds_a_part_page_up(item_count: int, pages: int) -> None:
    assert count_pages(item_count, 20) == pages


@pytest.mark.parametrize(
    ("page", "pages", "past"), [(1, 0, False), (2, 0, True), (3, 3, False), (4, 3, True)]
)
def test_a_page_is_past_the_end_only_beyond_the_last_or_the_first(
    page: int, pages: int, past: bool
) -> None:
    assert is_past_end(page, pages) is past


@pytest.mark.parametrize(("page", "shown"), [(2, (4, 5, 6)), (3, (7,))])
def test_a_page_cuts_its_slice_of_the_items(page: int, shown: tuple[int, ...]) -> None:
    assert cut_page((1, 2, 3, 4, 5, 6, 7), page, 3) == shown


@pytest.mark.parametrize(
    ("page", "footer"),
    [
        (1, "Things: page 1 of 2; next(page=2) shows the next 20."),
        (2, "Things: page 2 of 2."),
    ],
)
def test_the_footer_names_the_next_call_unless_on_the_last_page(page: int, footer: str) -> None:
    assert word_page_footer("Things", page, 2, 20, "next(page=2)") == footer


@pytest.mark.parametrize(
    ("pages", "refusal"),
    [
        (0, "There are no things yet."),
        (1, "There is only 1 page of things."),
        (3, "There are only 3 pages of things."),
    ],
)
def test_a_page_past_the_end_says_how_many_pages_there_are(pages: int, refusal: str) -> None:
    assert word_page_past_end("things", pages) == refusal
