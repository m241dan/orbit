from dataclasses import dataclass
from typing import Any, Literal

from orbit.agent.application.ports import PageFetcher, PageRefused, Reply, Tool
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.page_fetching import (
    MIRRORS_ONLY_REFUSAL,
    is_fetch_off,
    read_page_url,
    wrap_page,
)
from orbit.tracing import (
    AttributeKey,
    AttributeValue,
    SpanEventName,
    current_span,
    drop_unknown,
)

FetchOutcome = Literal["fetched", "refused"]


@dataclass(frozen=True)
class PageFetching:
    fetch: PageFetcher
    settings: HabitatSettings


@dataclass(frozen=True)
class _Fetched:
    reply: Reply
    outcome: FetchOutcome
    size: int


def build_fetch_page(pages: PageFetching, task_id: str | None) -> Tool:
    async def fetch_page(arguments: dict[str, Any]) -> Reply:
        url = read_page_url(arguments)
        fetched = await _fetch(pages, url)
        known: dict[str, AttributeValue | None] = {
            AttributeKey.TASK_ID: task_id,
            AttributeKey.FETCH_URL: url,
            AttributeKey.FETCH_OUTCOME: fetched.outcome,
            AttributeKey.FETCH_BYTES: fetched.size,
        }
        current_span().event(SpanEventName.FETCH_PAGE, drop_unknown(known))
        return fetched.reply

    return fetch_page


async def _fetch(pages: PageFetching, url: str) -> _Fetched:
    if is_fetch_off(pages.settings):
        return _refuse(MIRRORS_ONLY_REFUSAL)
    try:
        page = await pages.fetch(url, pages.settings.fetch_blocked)
    except PageRefused as exc:
        return _refuse(str(exc))
    return _Fetched(Reply(wrap_page(page)), "fetched", page.size)


def _refuse(reason: str) -> _Fetched:
    return _Fetched(Reply(reason, is_error=True), "refused", 0)
