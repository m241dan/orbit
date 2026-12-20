"""The transport's ``Authorization: Bearer`` header, written and read, and the loopback rules
both sides share."""

import pytest

from orbit.protocol import bearer_header, bearer_token
from orbit.protocol.transport import is_loopback, netloc, wrap_host


def test_bearer_token_reads_back_the_header_bearer_header_writes() -> None:
    assert bearer_token({k.lower(): v for k, v in bearer_header("abc").items()}) == "abc"


@pytest.mark.parametrize(
    ("header", "token"),
    [
        (None, ""),
        ("Bearer abc", "abc"),
        ("bearer abc", "abc"),
        ("BEARER abc", "abc"),
        ("Bearer  abc ", "abc"),
        ("Basic abc", ""),
        ("Bearer", ""),
        ("", ""),
    ],
)
def test_bearer_token_reads_only_bearer_authorization(header: str | None, token: str) -> None:
    headers = {} if header is None else {"authorization": header}
    assert bearer_token(headers) == token


def test_bearer_token_is_empty_without_headers() -> None:
    assert bearer_token(None) == ""


@pytest.mark.parametrize("host", ["127.0.0.1", "127.1.2.3", "::1", "localhost", "LocalHost"])
def test_localhost_and_loopback_addresses_are_loopback(host: str) -> None:
    assert is_loopback(host)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.2", "::", "2001:db8::1", "example.com", ""])
def test_other_hosts_are_not_loopback(host: str) -> None:
    assert not is_loopback(host)


@pytest.mark.parametrize(
    ("host", "location"),
    [("127.0.0.1", "127.0.0.1:80"), ("example.com", "example.com:80"), ("::1", "[::1]:80")],
)
def test_a_netloc_brackets_an_ipv6_host_alone(host: str, location: str) -> None:
    assert netloc(host, 80) == location


@pytest.mark.parametrize(
    ("host", "bracketed"),
    [("127.0.0.1", "127.0.0.1"), ("example.com", "example.com"), ("::1", "[::1]")],
)
def test_wrapping_a_host_brackets_an_ipv6_address_alone(host: str, bracketed: str) -> None:
    assert wrap_host(host) == bracketed
