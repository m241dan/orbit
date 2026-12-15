"""Fetching pages for ``fetch_page`` with httpx, through a stand-in transport and resolver: each
URL and redirect checked, the connection made to the address checked, HTML as Markdown, at most
2 MB read, and every refusal saying why."""

import asyncio
import socket
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta

import httpx
import pytest

from orbit.agent.application.ports import PageRefused
from orbit.agent.domain.page_fetching import MAX_PAGE_BYTES, FetchedPage
from orbit.agent.external.page_fetcher import HttpxPageFetcher

PUBLIC = "93.184.215.14"
"""The public address the stand-in resolver gives every host it isn't told of."""

Handler = Callable[[httpx.Request], httpx.Response]


class Resolver:
    """Resolves each host to the addresses ``hosts`` give it, else to :data:`PUBLIC`, noting
    every host it's asked."""

    def __init__(self, hosts: Mapping[str, Sequence[str]] | None = None) -> None:
        self.hosts = dict(hosts or {})
        self.asked: list[str] = []

    async def __call__(self, host: str) -> Sequence[str]:
        self.asked.append(host)
        return self.hosts.get(host, [PUBLIC])


def html(body: str, **headers: str) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "text/html", **headers}, text=body)


def redirect(location: str, **headers: str) -> httpx.Response:
    return httpx.Response(302, headers={"location": location, **headers})


class Site:
    """A stand-in web: answers each request by its ``Host`` and path, as ``pages`` say, noting
    every request."""

    def __init__(self, pages: Mapping[str, httpx.Response]) -> None:
        self.pages = pages
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.pages[f"{request.headers['host']}{request.url.path}"]


def fetcher(handler: Handler, resolver: Resolver | None = None) -> HttpxPageFetcher:
    return HttpxPageFetcher(resolver or Resolver(), httpx.MockTransport(handler))


async def fetch(handler: Handler, url: str, blocked: Sequence[str] = ()) -> FetchedPage:
    return await fetcher(handler).fetch(url, blocked)


async def refusal(handler: Handler, url: str, blocked: Sequence[str] = ()) -> str:
    with pytest.raises(PageRefused) as refused:
        await fetch(handler, url, blocked)
    return str(refused.value)


async def test_a_public_pages_html_comes_back_as_markdown() -> None:
    site = Site({"example.com/": html("<h1>Title</h1><p>See <a href='/x'>x</a>.</p>")})
    page = await fetch(site, "https://example.com/")
    assert page.url == "https://example.com/"
    assert page.text.strip() == "Title\n=====\n\nSee [x](/x)."
    assert not page.cut


async def test_the_request_goes_to_the_address_checked_naming_the_host_and_nothing_else() -> None:
    site = Site({"example.com/a": html("ok")})
    await fetch(site, "https://example.com/a?q=1#part")
    [request] = site.requests
    assert (request.method, str(request.url)) == ("GET", f"https://{PUBLIC}/a?q=1")
    assert request.extensions["sni_hostname"] == "example.com"
    assert sorted(request.headers.keys()) == ["accept", "host", "user-agent"]
    assert request.headers["host"] == "example.com"


async def test_a_host_at_an_ipv6_address_is_reached_at_the_address_in_brackets() -> None:
    site = Site({"example.com/a": html("ok")})
    resolver = Resolver({"example.com": ["2606:2800:21f:cb07::1"]})
    page = await fetcher(site, resolver).fetch("https://example.com/a", ())
    [request] = site.requests
    assert page.text.strip() == "ok"
    assert str(request.url) == "https://[2606:2800:21f:cb07::1]/a"
    assert request.headers["host"] == "example.com"
    assert request.extensions["sni_hostname"] == "example.com"


async def test_text_and_json_come_back_as_they_are() -> None:
    body = '{"a": "<b>"}'
    answer = httpx.Response(200, headers={"content-type": "application/json"}, text=body)
    page = await fetch(Site({"example.com/j": answer}), "https://example.com/j")
    assert page.text == body


async def test_a_body_in_a_charset_named_is_read_in_it() -> None:
    answer = httpx.Response(
        200,
        headers={"content-type": "text/plain; charset=latin-1"},
        content="café".encode("latin-1"),
    )
    assert (await fetch(Site({"example.com/": answer}), "https://example.com/")).text == "café"


async def test_a_body_in_an_unknown_charset_is_read_as_utf_8() -> None:
    answer = httpx.Response(
        200, headers={"content-type": "text/plain; charset=x-nothing"}, content="café".encode()
    )
    assert (await fetch(Site({"example.com/": answer}), "https://example.com/")).text == "café"


async def test_a_body_past_2_mb_is_cut_there() -> None:
    answer = httpx.Response(200, headers={"content-type": "text/plain"}, content=b"a" * 3_000_000)
    page = await fetch(Site({"example.com/": answer}), "https://example.com/")
    assert (page.size, len(page.text), page.cut) == (MAX_PAGE_BYTES, MAX_PAGE_BYTES, True)


async def test_html_that_cant_be_turned_into_markdown_is_refused() -> None:
    nested = "<div>" * 5000 + "x" + "</div>" * 5000
    assert await refusal(Site({"example.com/": html(nested)}), "https://example.com/") == (
        "Couldn't read the page at https://example.com/: its HTML couldn't be turned into Markdown."
    )


async def test_a_page_of_another_type_is_refused_naming_it() -> None:
    answer = httpx.Response(200, headers={"content-type": "application/octet-stream"}, content=b"x")
    assert await refusal(Site({"example.com/f": answer}), "https://example.com/f") == (
        "fetch_page returns only HTML, text and JSON, and https://example.com/f is"
        " application/octet-stream."
    )


async def test_an_answer_that_isnt_a_success_is_refused() -> None:
    site = Site({"example.com/": httpx.Response(404, text="gone")})
    assert await refusal(site, "https://example.com/") == "https://example.com/ answered 404."


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("http://example.com/", "only https://"),
        ("https://user@example.com/", "user info"),
        ("https://example.com:8443/", "only to port 443"),
        ("https://orbit-web/", "one of Orbit's own services"),
    ],
)
async def test_a_url_refused_is_never_resolved_or_asked_for(url: str, reason: str) -> None:
    site = Site({})
    resolver = Resolver()
    with pytest.raises(PageRefused, match=reason):
        await fetcher(site, resolver).fetch(url, ())
    assert (resolver.asked, site.requests) == ([], [])


async def test_a_loopback_address_is_refused_by_the_systems_resolver() -> None:
    site = Site({})
    with pytest.raises(
        PageRefused, match=r"127\.0\.0\.1 resolves to 127\.0\.0\.1, which isn't a public"
    ):
        await HttpxPageFetcher(transport=httpx.MockTransport(site)).fetch("https://127.0.0.1/", ())
    assert site.requests == []


async def test_a_host_resolving_to_a_private_address_is_refused() -> None:
    site = Site({})
    resolver = Resolver({"inside.example": ["10.0.0.5"]})
    with pytest.raises(PageRefused, match=r"inside\.example resolves to 10\.0\.0\.5"):
        await fetcher(site, resolver).fetch("https://inside.example/", ())
    assert site.requests == []


async def test_a_host_that_doesnt_resolve_is_refused() -> None:
    async def fail(host: str) -> Sequence[str]:
        raise socket.gaierror("no such host")

    fetching = HttpxPageFetcher(fail, httpx.MockTransport(Site({})))
    with pytest.raises(PageRefused, match=r"^nowhere.example doesn't resolve\.$"):
        await fetching.fetch("https://nowhere.example/", ())


async def test_a_blocked_host_is_refused_naming_the_owners_block() -> None:
    reason = await refusal(Site({}), "https://docs.example.com/", ["example.com"])
    assert reason == "The owner blocked docs.example.com."


async def test_a_redirect_is_followed_to_its_page() -> None:
    site = Site({"a.example/": redirect("https://b.example/x"), "b.example/x": html("<p>B</p>")})
    page = await fetch(site, "https://a.example/")
    assert (page.url, page.text.strip()) == ("https://b.example/x", "B")


async def test_a_redirect_to_a_blocked_host_is_refused_there() -> None:
    site = Site({"a.example/": redirect("https://docs.example.com/x")})
    reason = await refusal(site, "https://a.example/", ["example.com"])
    assert reason == (
        "Refused the redirect from https://a.example/: The owner blocked docs.example.com."
    )
    assert len(site.requests) == 1


async def test_a_redirect_to_loopback_is_refused_there() -> None:
    site = Site({"a.example/": redirect("https://127.0.0.1/")})
    resolver = Resolver({"127.0.0.1": ["127.0.0.1"]})
    with pytest.raises(PageRefused, match="which isn't a public address"):
        await fetcher(site, resolver).fetch("https://a.example/", ())
    assert len(site.requests) == 1


def hops(count: int) -> dict[str, httpx.Response]:
    """A site redirecting ``count`` times, from ``/0`` on, to a page."""
    chain = {f"a.example/{hop}": redirect(f"/{hop + 1}") for hop in range(count)}
    return {**chain, f"a.example/{count}": html("end")}


async def test_five_redirects_are_followed() -> None:
    assert (await fetch(Site(hops(5)), "https://a.example/0")).url == "https://a.example/5"


async def test_six_redirects_are_refused() -> None:
    reason = await refusal(Site(hops(6)), "https://a.example/0")
    assert reason.endswith("fetch_page follows at most 5 redirects.")


async def test_no_cookie_an_answer_sets_is_sent_on() -> None:
    site = Site({"a.example/": redirect("/b", **{"set-cookie": "s=1"}), "a.example/b": html("b")})
    await fetch(site, "https://a.example/")
    assert "cookie" not in site.requests[1].headers


async def test_a_fetch_taking_too_long_is_given_up() -> None:
    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.Event().wait()
        raise AssertionError("never answered")

    fetching = HttpxPageFetcher(Resolver(), httpx.MockTransport(hang), timedelta(milliseconds=10))
    with pytest.raises(PageRefused, match="took longer than 30 seconds"):
        await fetching.fetch("https://a.example/", ())


async def test_a_failed_connection_is_refused_saying_why() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection reset")

    assert await refusal(fail, "https://a.example/") == (
        "Couldn't fetch https://a.example/: connection reset"
    )


async def test_a_failure_without_a_message_is_named_by_its_kind() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError("")

    assert (
        await refusal(fail, "https://a.example/") == "Couldn't fetch https://a.example/: ReadError"
    )
