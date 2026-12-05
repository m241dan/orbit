"""The web relay's rules: the ``Host`` and ``Origin`` it answers, the files request paths name and
how they're sent, and cutting close reasons."""

import re

import pytest

from orbit.web.rules import (
    CLOSE_REASON_LIMIT,
    cut_reason,
    find_asset,
    is_host_accepted,
    is_origin_accepted,
    parse_listen,
    pick_cache_control,
    pick_content_type,
)


@pytest.mark.parametrize(
    ("host", "allowed", "accepted"),
    [
        ("localhost:8433", frozenset(), True),
        ("LocalHost:8433", frozenset(), True),
        ("127.0.0.1:1", frozenset(), True),
        ("127.0.0.1", frozenset(), True),
        ("[::1]:8433", frozenset(), True),
        ("[::1]", frozenset(), True),
        ("evil.example:8433", frozenset(), False),
        ("evil.example", frozenset({"evil.example"}), True),
        ("Evil.Example:80", frozenset({"EVIL.example"}), True),
        ("localhost.evil.example", frozenset(), False),
        ("[::2]:8433", frozenset(), False),
        (None, frozenset({"evil.example"}), False),
    ],
)
def test_a_host_is_accepted_when_it_names_loopback_or_an_allowed_name(
    host: str | None, allowed: frozenset[str], accepted: bool
) -> None:
    assert is_host_accepted(host, allowed) is accepted


@pytest.mark.parametrize(
    ("host", "origin", "accepted"),
    [
        ("localhost:8433", "http://localhost:8433", True),
        ("localhost:8433", "https://localhost:8433", True),
        ("localhost:8433", "http://localhost:9999", False),
        ("localhost:8433", "http://evil.example", False),
        ("localhost:8433", "http://localhost:8433/", False),
        ("localhost:8433", None, False),
        (None, "http://localhost:8433", False),
    ],
)
def test_an_origin_is_accepted_only_when_it_is_the_hosts_own(
    host: str | None, origin: str | None, accepted: bool
) -> None:
    assert is_origin_accepted(host, origin) is accepted


@pytest.mark.parametrize(
    ("path", "relative"),
    [
        ("/", "index.html"),
        ("/?linked=1", "index.html"),
        ("/assets/app-abc.js", "assets/app-abc.js"),
        ("/assets/app-abc.js?v=2", "assets/app-abc.js"),
        ("//favicon.ico", "favicon.ico"),
        ("/a%20b.txt", "a b.txt"),
        ("/assets/", "assets/"),
    ],
)
def test_a_request_path_names_the_file_under_the_assets(path: str, relative: str) -> None:
    assert find_asset(path) == relative


@pytest.mark.parametrize(
    "path",
    [
        "/../secret",
        "/%2e%2e/secret",
        "/assets/../../x",
        "/assets/..",
        "/a%00b",
        "/a%5cb",
        "/a\\b",
        "//",
        "",
    ],
)
def test_a_request_path_climbing_or_odd_names_no_file(path: str) -> None:
    assert find_asset(path) is None


@pytest.mark.parametrize(
    ("relative", "cache"),
    [
        ("assets/app-abc.js", "max-age=31536000, immutable"),
        ("index.html", "no-cache"),
        ("favicon.ico", "no-cache"),
    ],
)
def test_only_hashed_assets_are_cached_for_good(relative: str, cache: str) -> None:
    assert pick_cache_control(relative) == cache


@pytest.mark.parametrize(
    ("relative", "kind"),
    [
        ("index.html", "text/html; charset=utf-8"),
        ("assets/app-abc.js", "text/javascript"),
        ("assets/app-abc.css", "text/css"),
        ("data", "application/octet-stream"),
    ],
)
def test_a_file_is_sent_as_its_kind(relative: str, kind: str) -> None:
    assert pick_content_type(relative) == kind


def test_a_short_reason_is_kept_whole() -> None:
    assert cut_reason("control plane unreachable") == "control plane unreachable"


def test_a_long_reason_is_cut_to_the_close_frames_limit_ending_in_an_ellipsis() -> None:
    reason = cut_reason("x" * 300)
    assert len(reason.encode()) == CLOSE_REASON_LIMIT
    assert reason.endswith("…")


def test_a_cut_reason_never_splits_a_character() -> None:
    reason = cut_reason("é" * 100)
    assert len(reason.encode()) <= CLOSE_REASON_LIMIT
    assert reason == "é" * 60 + "…"


@pytest.mark.parametrize(
    ("listen", "address"),
    [
        ("127.0.0.1:8433", ("127.0.0.1", 8433)),
        ("0.0.0.0:0", ("0.0.0.0", 0)),
        ("[::1]:8433", ("::1", 8433)),
        ("localhost:65535", ("localhost", 65535)),
    ],
)
def test_listen_names_a_host_and_port(listen: str, address: tuple[str, int]) -> None:
    assert parse_listen(listen) == address


@pytest.mark.parametrize(
    "listen",
    [
        "127.0.0.1",
        "127.0.0.1:",
        "127.0.0.1:port",
        "127.0.0.1:65536",
        ":8433",
        "[]:8433",
        "::1:8433",
        "h:-1",
        "h:٣",
    ],
)
def test_listen_without_a_host_and_port_is_refused(listen: str) -> None:
    with pytest.raises(ValueError, match=re.escape(listen)):
        parse_listen(listen)
