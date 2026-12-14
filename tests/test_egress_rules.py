"""The gateway's relay rules: its listen address, its upstream, and the headers it passes."""

import pytest

from orbit.agent.domain.egress import (
    Listen,
    Upstream,
    build_downstream_headers,
    build_upstream_headers,
    is_mcp_loopback,
    parse_listen,
    parse_upstream,
)

UPSTREAM = Upstream("orbit", 18779, "/mcp")


@pytest.mark.parametrize("address", ["127.0.0.1", "::1", "::ffff:127.0.0.1"])
def test_the_loopback_address_in_either_family_is_loopback(address: str) -> None:
    assert is_mcp_loopback(address)


@pytest.mark.parametrize(
    "address", ["127.0.0.2", "::ffff:127.0.0.2", "10.89.0.3", "fd00::3", "", "localhost"]
)
def test_any_other_address_or_none_is_beyond_loopback(address: str) -> None:
    assert not is_mcp_loopback(address)


@pytest.mark.parametrize(
    ("listen", "parsed"),
    [
        ("0.0.0.0:8080", Listen("0.0.0.0", 8080)),
        ("[::]:0", Listen("::", 0)),
        ("gateway:65535", Listen("gateway", 65535)),
    ],
)
def test_a_listen_address_names_its_host_and_port(listen: str, parsed: Listen) -> None:
    assert parse_listen(listen) == parsed


@pytest.mark.parametrize("listen", [":8080", "::1:8080", "host:", "host:http", "host:65536"])
def test_a_listen_address_without_a_host_or_port_is_refused(listen: str) -> None:
    with pytest.raises(ValueError):
        parse_listen(listen)


@pytest.mark.parametrize(
    ("url", "parsed"),
    [
        ("http://orbit:18779/mcp", Upstream("orbit", 18779, "/mcp")),
        ("http://10.89.0.3:1/", Upstream("10.89.0.3", 1, "/")),
        ("http://[fd00::3]:8080/mcp", Upstream("fd00::3", 8080, "/mcp")),
    ],
)
def test_an_upstream_names_its_host_port_and_path(url: str, parsed: Upstream) -> None:
    assert parse_upstream(url) == parsed


@pytest.mark.parametrize(
    "url",
    [
        "https://orbit:18779/mcp",
        "http://:18779/mcp",
        "http://orbit/mcp",
        "http://orbit:0/mcp",
        "http://orbit:70000/mcp",
        "http://orbit:18779",
        "http://user:pw@orbit:18779/mcp",
        "http://orbit:18779/mcp?a=1",
        "http://orbit:18779/mcp#here",
    ],
)
def test_an_upstream_that_isnt_a_plain_http_url_with_a_port_and_path_is_refused(url: str) -> None:
    with pytest.raises(ValueError):
        parse_upstream(url)


def test_an_upstream_is_reached_at_its_url_and_named_as_loopback_on_its_port() -> None:
    assert UPSTREAM.url == "http://orbit:18779/mcp"
    assert Upstream("fd00::3", 80, "/mcp").url == "http://[fd00::3]:80/mcp"
    assert UPSTREAM.host_header == "127.0.0.1:18779"


def test_a_request_keeps_its_headers_but_the_connections_with_host_set() -> None:
    headers = [
        ("Host", "orbit-gateway-local:8080"),
        ("Authorization", "Bearer tok"),
        ("Mcp-Session-Id", "s1"),
        ("Mcp-Protocol-Version", "2025-06-18"),
        ("Connection", "keep-alive"),
        ("Transfer-Encoding", "chunked"),
        ("Accept", "text/event-stream"),
    ]
    assert build_upstream_headers(headers, UPSTREAM) == [
        ("host", "127.0.0.1:18779"),
        ("Authorization", "Bearer tok"),
        ("Mcp-Session-Id", "s1"),
        ("Mcp-Protocol-Version", "2025-06-18"),
        ("Accept", "text/event-stream"),
    ]


def test_an_answer_keeps_its_headers_but_the_connections() -> None:
    headers = [
        ("content-type", "text/event-stream"),
        ("Keep-Alive", "timeout=5"),
        ("mcp-session-id", "s1"),
        ("set-cookie", "a=1"),
        ("set-cookie", "b=2"),
    ]
    assert build_downstream_headers(headers) == [
        ("content-type", "text/event-stream"),
        ("mcp-session-id", "s1"),
        ("set-cookie", "a=1"),
        ("set-cookie", "b=2"),
    ]
