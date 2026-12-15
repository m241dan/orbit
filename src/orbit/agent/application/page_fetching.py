"""``fetch_page`` as agents call it: the page at a URL, fetched in ``orbit serve`` and framed as
untrusted text, refused while the network is ``mirrors-only``, each call recorded as an
``orbit.fetch_page`` event naming its task, URL, outcome and size."""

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
"""How a ``fetch_page`` call came out, as its event records it."""


@dataclass(frozen=True)
class PageFetching:
    """How ``fetch_page`` fetches pages: through ``fetch``, as the habitat ``settings`` say,
    their network mode and the hosts the owner blocked."""

    fetch: PageFetcher
    settings: HabitatSettings


@dataclass(frozen=True)
class _Fetched:
    """What a call got: its ``reply``, its ``outcome`` and the ``size`` in bytes of the page
    read, 0 for none."""

    reply: Reply
    outcome: FetchOutcome
    size: int


def build_fetch_page(pages: PageFetching, task_id: str | None) -> Tool:
    """``fetch_page`` as an agent working on task ``task_id``, if it has one, calls it: the page
    ``pages`` fetch, framed as untrusted, or why it's refused, each call recorded on the span
    current, that of the call."""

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
    """What fetching ``url`` with ``pages`` gets: the page, framed, or the refusal, every one
    while the network is ``mirrors-only``."""
    if is_fetch_off(pages.settings):
        return _refuse(MIRRORS_ONLY_REFUSAL)
    try:
        page = await pages.fetch(url, pages.settings.fetch_blocked)
    except PageRefused as exc:
        return _refuse(str(exc))
    return _Fetched(Reply(wrap_page(page)), "fetched", page.size)


def _refuse(reason: str) -> _Fetched:
    """A call refused for ``reason``."""
    return _Fetched(Reply(reason, is_error=True), "refused", 0)
