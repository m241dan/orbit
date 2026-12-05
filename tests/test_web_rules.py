"""The web relay's rules: the ``Host`` and ``Origin`` it answers, the files request paths name and
how they're sent, what each request gets, and closing the browser after
the upstream closed or when none could be opened."""

import re

import pytest

from orbit.web.closes import (
    HANDSHAKE_REFUSED_CLOSE,
    TOKEN_REFUSED_CLOSE,
    UNREACHABLE_CLOSE,
    UNREACHABLE_REASON,
)
from orbit.web.rules import (
    CLOSE_REASON_LIMIT,
    Asset,
    Config,
    Forbidden,
    HandshakeRefusal,
    Health,
    MethodNotAllowed,
    NotFound,
    Refusal,
    RequestDecision,
    RequestHeaders,
    TokenRefusal,
    Unreachable,
    Upgrade,
    choose_browser_close,
    choose_refusal_close,
    cut_reason,
    decide_request,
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
        ("/assets/app-abc.js", "assets/app-abc.js"),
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
        ("logo.svg", "image/svg+xml"),
        ("assets/a.png", "image/png"),
        ("assets/a.jpg", "image/jpeg"),
        ("assets/a.gif", "image/gif"),
        ("assets/a.webp", "image/webp"),
        ("favicon.ico", "image/vnd.microsoft.icon"),
        ("assets/font.woff", "font/woff"),
        ("assets/font.woff2", "font/woff2"),
        ("data.json", "application/json"),
        ("assets/app-abc.js.map", "application/json"),
        ("site.webmanifest", "application/manifest+json"),
        ("robots.txt", "text/plain"),
        ("INDEX.HTML", "text/html; charset=utf-8"),
        ("data", "application/octet-stream"),
        ("archive.tar.gz", "application/octet-stream"),
        ("assets.css/data", "application/octet-stream"),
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


_HOST = "localhost:8433"
_OWN = RequestHeaders(host=_HOST, origin=f"http://{_HOST}")


@pytest.mark.parametrize(
    ("method", "path", "headers", "decision"),
    [
        ("GET", "/", _OWN, Asset("index.html")),
        ("GET", "/?linked=1", _OWN, Asset("index.html")),
        ("GET", "/assets/app-abc.js?v=2", _OWN, Asset("assets/app-abc.js")),
        ("GET", "/../secret", _OWN, NotFound()),
        ("POST", "/assets/app-abc.js", _OWN, MethodNotAllowed()),
        ("POST", "/missing.js", _OWN, MethodNotAllowed()),
        ("GET", "/healthz", _OWN, Health()),
        ("POST", "/healthz", _OWN, Health()),
        ("GET", "/config.json?x=1", _OWN, Config()),
        ("DELETE", "/config.json", _OWN, Config()),
        ("GET", "/ws", _OWN, Upgrade(linked=False)),
        ("GET", "/ws?x=1", _OWN, Upgrade(linked=False)),
        ("GET", "/ws?linked=1", _OWN, Upgrade(linked=True)),
        ("GET", "/ws?x=1&linked=1", _OWN, Upgrade(linked=True)),
        ("GET", "/ws?linked=10", _OWN, Upgrade(linked=False)),
        ("GET", "/ws", RequestHeaders(_HOST, "http://evil.example"), Forbidden()),
        ("GET", "/ws", RequestHeaders(_HOST, None), Forbidden()),
        ("GET", "/", RequestHeaders("evil.example", "http://evil.example"), Forbidden()),
        ("GET", "/healthz", RequestHeaders(None, None), Forbidden()),
        ("GET", "/ws", RequestHeaders("evil.example", "http://evil.example"), Forbidden()),
    ],
)
def test_a_request_gets_what_its_host_route_origin_and_method_allow(
    method: str, path: str, headers: RequestHeaders, decision: RequestDecision
) -> None:
    assert decide_request(method, path, headers, frozenset()) == decision


def test_a_request_to_an_allowed_host_is_answered() -> None:
    headers = RequestHeaders(host="orbit.example", origin=None)

    assert decide_request("GET", "/healthz", headers, frozenset({"orbit.example"})) == Health()


_UNREACHABLE = (UNREACHABLE_CLOSE, UNREACHABLE_REASON)


@pytest.mark.parametrize(
    ("received", "close"),
    [
        (None, _UNREACHABLE),
        ((1005, ""), _UNREACHABLE),
        ((1006, ""), _UNREACHABLE),
        ((1015, "tls"), _UNREACHABLE),
        ((1000, "bye"), (1000, "bye")),
        ((4001, "x" * 300), (4001, cut_reason("x" * 300))),
    ],
)
def test_the_browser_closes_as_the_upstream_did_or_as_unreachable(
    received: tuple[int, str] | None, close: tuple[int, str]
) -> None:
    assert choose_browser_close(received) == close


def test_a_long_upstream_reason_is_cut_to_the_close_frames_limit() -> None:
    _, reason = choose_browser_close((4001, "x" * 300))

    assert len(reason.encode()) == CLOSE_REASON_LIMIT


_LONG_REASON = "x" * 300
_CUT_LONG_REASON = "x" * (CLOSE_REASON_LIMIT - len("…".encode())) + "…"


@pytest.mark.parametrize(
    ("refusal", "close"),
    [
        (TokenRefusal("token rejected"), (TOKEN_REFUSED_CLOSE, "token rejected")),
        (TokenRefusal(_LONG_REASON), (TOKEN_REFUSED_CLOSE, _CUT_LONG_REASON)),
        (HandshakeRefusal("tls refused"), (HANDSHAKE_REFUSED_CLOSE, "tls refused")),
        (HandshakeRefusal(_LONG_REASON), (HANDSHAKE_REFUSED_CLOSE, _CUT_LONG_REASON)),
        (Unreachable(), _UNREACHABLE),
    ],
)
def test_a_refused_upstream_closes_the_browser_with_its_code_and_cut_message(
    refusal: Refusal, close: tuple[int, str]
) -> None:
    assert choose_refusal_close(refusal) == close


def test_a_cut_refusal_reason_fills_the_close_frames_limit() -> None:
    _, reason = choose_refusal_close(TokenRefusal(_LONG_REASON))

    assert len(reason.encode()) == CLOSE_REASON_LIMIT
