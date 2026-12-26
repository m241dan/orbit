from collections.abc import Mapping, Sequence
from typing import Any

from orbit.agent.domain.refusals import ArgumentsRefused

NO_PAGE = "page must be a whole number, 1 or more."


def read_page_number(arguments: Mapping[str, Any]) -> int | ArgumentsRefused:
    page = arguments.get("page", 1)
    if isinstance(page, int) and not isinstance(page, bool) and page >= 1:
        return page
    return ArgumentsRefused(NO_PAGE)


def count_pages(item_count: int, per_page: int) -> int:
    return -(-item_count // per_page)


def is_past_end(page: int, pages: int) -> bool:
    return page > max(pages, 1)


def cut_page[T](items: Sequence[T], page: int, per_page: int) -> Sequence[T]:
    start = (page - 1) * per_page
    return items[start : start + per_page]


def word_page_footer(heading: str, page: int, pages: int, per_page: int, next_call: str) -> str:
    """The footer under page ``page`` of ``pages``, naming ``next_call`` unless it's the last."""
    opening = f"{heading}: page {page} of {pages}"
    if page == pages:
        return f"{opening}."
    return f"{opening}; {next_call} shows the next {per_page}."


def word_page_past_end(things: str, pages: int) -> str:
    if pages == 0:
        return f"There are no {things} yet."
    if pages == 1:
        return f"There is only 1 page of {things}."
    return f"There are only {pages} pages of {things}."
