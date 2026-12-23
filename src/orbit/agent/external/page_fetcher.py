import asyncio
import socket
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx
from markdownify import markdownify

from orbit.agent.application.ports import PageRefused
from orbit.agent.domain.egress import HTTPS_PORT
from orbit.agent.domain.page_fetching import (
    ACCEPT,
    FETCH_TIMEOUT,
    MAX_PAGE_BYTES,
    USER_AGENT,
    FetchedPage,
    PageRefusal,
    PageTarget,
    check_page_url,
    choose_address,
    classify_content,
    find_redirect,
    follow_redirect,
    word_fetch_failure,
    word_status,
    word_timeout,
    word_unconvertible,
    word_unresolved,
    word_unsupported,
)

Resolve = Callable[[str], Awaitable[Sequence[str]]]
"""The addresses a host resolves to. Raises ``OSError`` when it doesn't resolve."""


async def resolve_host(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, HTTPS_PORT, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _ensure_unrefused[T](checked: T | PageRefusal) -> T:
    if isinstance(checked, PageRefusal):
        raise PageRefused(checked.reason)
    return checked


class HttpxPageFetcher:
    def __init__(
        self,
        resolve: Resolve = resolve_host,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: timedelta = FETCH_TIMEOUT,
    ) -> None:
        self._resolve = resolve
        self._transport = transport
        self._timeout = timeout

    async def fetch(self, url: str, blocked: Collection[str]) -> FetchedPage:
        target = _ensure_unrefused(check_page_url(url, blocked))
        try:
            async with asyncio.timeout(self._timeout.total_seconds()):
                return await self._fetch_from(target, blocked, 0)
        except TimeoutError:
            raise PageRefused(word_timeout(url)) from None
        except httpx.HTTPError as exc:
            raise PageRefused(word_fetch_failure(url, str(exc) or type(exc).__name__)) from exc

    async def _fetch_from(
        self, target: PageTarget, blocked: Collection[str], hops: int
    ) -> FetchedPage:
        address = await self._find_address(target.host)
        async with self._open(target, address) as response:
            location = find_redirect(response.status_code, response.headers.get("location"))
            if location is None:
                return await _read_page(target.url, response)
        following = _ensure_unrefused(follow_redirect(target.url, location, hops + 1, blocked))
        return await self._fetch_from(following, blocked, hops + 1)

    async def _find_address(self, host: str) -> str:
        try:
            addresses = await self._resolve(host)
        except OSError:
            raise PageRefused(word_unresolved(host)) from None
        return _ensure_unrefused(choose_address(host, addresses))

    @asynccontextmanager
    async def _open(self, target: PageTarget, address: str) -> AsyncIterator[httpx.Response]:
        request = httpx.Request(
            "GET",
            httpx.URL(target.url).copy_with(host=address, fragment=None),
            headers={"Host": target.host, "User-Agent": USER_AGENT, "Accept": ACCEPT},
            extensions={"sni_hostname": target.host},
        )
        async with httpx.AsyncClient(transport=self._transport, trust_env=False) as client:
            response = await client.send(request, stream=True)
            try:
                yield response
            finally:
                await response.aclose()


async def _read_page(url: str, response: httpx.Response) -> FetchedPage:
    if not response.is_success:
        raise PageRefused(word_status(url, response.status_code))
    content_type = response.headers.get("content-type", "")
    kind = classify_content(content_type)
    if kind is None:
        raise PageRefused(word_unsupported(url, content_type))
    body, cut = await _read_capped(response)
    text = _decode(body, response.charset_encoding)
    shown = await _convert(url, text) if kind == "html" else text
    return FetchedPage(url, shown, len(body), cut)


async def _convert(url: str, html: str) -> str:
    try:
        return await asyncio.to_thread(markdownify, html)
    except Exception:
        raise PageRefused(word_unconvertible(url)) from None


async def _read_capped(response: httpx.Response) -> tuple[bytes, bool]:
    chunks: list[bytes] = []
    read = 0
    async for chunk in response.aiter_bytes():
        chunks.append(chunk)
        read += len(chunk)
        if read > MAX_PAGE_BYTES:
            break
    body = b"".join(chunks)
    return body[:MAX_PAGE_BYTES], len(body) > MAX_PAGE_BYTES


def _decode(body: bytes, charset: str | None) -> str:
    try:
        return body.decode(charset or "utf-8", errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")
