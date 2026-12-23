from dataclasses import dataclass
from typing import assert_never
from urllib.parse import unquote

from orbit.web.closes import (
    HANDSHAKE_REFUSED_CLOSE,
    TOKEN_REFUSED_CLOSE,
    UNREACHABLE_CLOSE,
    UNREACHABLE_REASON,
)
from orbit.wording import keep_head_bytes

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

IMMUTABLE_CACHE = "max-age=31536000, immutable"

NO_CACHE = "no-cache"

FRAME_OPTIONS = "DENY"

CONTENT_SECURITY_POLICY = "frame-ancestors 'none'; img-src 'self' data:"

CONTENT_TYPE_OPTIONS = "nosniff"

CLOSE_REASON_LIMIT = 123

_CUT_MARK = "…"

_UNSENDABLE_CLOSES = frozenset({1005, 1006, 1015})

_CONTENT_TYPES = {
    "html": "text/html; charset=utf-8",
    "js": "text/javascript",
    "css": "text/css",
    "svg": "image/svg+xml",
    "png": "image/png",
    "jpg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "ico": "image/vnd.microsoft.icon",
    "woff": "font/woff",
    "woff2": "font/woff2",
    "json": "application/json",
    "map": "application/json",
    "webmanifest": "application/manifest+json",
    "txt": "text/plain",
}

_UNKNOWN_CONTENT_TYPE = "application/octet-stream"

_MAX_PORT = 65535


def parse_listen(listen: str) -> tuple[str, int]:
    """The host and port ``listen``, ``HOST:PORT`` or ``[IPV6]:PORT``, names. Raises
    :class:`ValueError` if it names no host, an IPv6 host without brackets, or no port from 0 to
    65535."""
    host, _, port = listen.rpartition(":")
    return _parse_listen_host(host, listen), _parse_listen_port(port, listen)


def _parse_listen_host(host: str, listen: str) -> str:
    bracketed = host.startswith("[") and host.endswith("]")
    hostname = host[1:-1] if bracketed else host
    if not hostname or (":" in hostname and not bracketed):
        raise ValueError(f"no host in {listen}")
    return hostname


def _parse_listen_port(port: str, listen: str) -> int:
    if not (port.isascii() and port.isdecimal()) or int(port) > _MAX_PORT:
        raise ValueError(f"no port from 0 to {_MAX_PORT} in {listen}")
    return int(port)


def is_host_accepted(host_header: str | None, allowed: frozenset[str]) -> bool:
    if host_header is None:
        return False
    hostname = _find_hostname(host_header)
    return hostname in LOOPBACK_HOSTS or hostname in {name.lower() for name in allowed}


def _find_hostname(host_header: str) -> str:
    if host_header.startswith("["):
        return host_header[1:].partition("]")[0].lower()
    return host_header.partition(":")[0].lower()


def is_origin_accepted(host_header: str | None, origin_header: str | None) -> bool:
    if host_header is None or origin_header is None:
        return False
    return origin_header in {f"http://{host_header}", f"https://{host_header}"}


@dataclass(frozen=True)
class Forbidden:
    pass


@dataclass(frozen=True)
class Health:
    pass


@dataclass(frozen=True)
class Config:
    pass


@dataclass(frozen=True)
class MethodNotAllowed:
    pass


@dataclass(frozen=True)
class Asset:
    relative: str


@dataclass(frozen=True)
class NotFound:
    pass


@dataclass(frozen=True)
class Upgrade:
    linked: bool


RequestDecision = Forbidden | Health | Config | MethodNotAllowed | Asset | NotFound | Upgrade


@dataclass(frozen=True)
class RequestHeaders:
    host: str | None
    origin: str | None


def decide_request(
    method: str, request_path: str, headers: RequestHeaders, allowed: frozenset[str]
) -> RequestDecision:
    route, _, query = request_path.partition("?")
    if not is_host_accepted(headers.host, allowed):
        return Forbidden()
    match route:
        case "/ws":
            return _decide_upgrade(headers, query)
        case "/healthz":
            return Health()
        case "/config.json":
            return Config()
    return _decide_asset(method, route)


def _decide_asset(method: str, route: str) -> MethodNotAllowed | Asset | NotFound:
    if method != "GET":
        return MethodNotAllowed()
    relative = find_asset(route)
    return NotFound() if relative is None else Asset(relative)


def _decide_upgrade(headers: RequestHeaders, query: str) -> Upgrade | Forbidden:
    if not is_origin_accepted(headers.host, headers.origin):
        return Forbidden()
    return Upgrade(linked="linked=1" in query.split("&"))


def find_asset(route: str) -> str | None:
    """The file, relative to the assets directory, that ``route`` asks for; none when it,
    percent-decoded, climbs with ``..``, holds a NUL or a backslash, or is empty."""
    path = unquote(route)
    if path == "/":
        return "index.html"
    relative = path.lstrip("/")
    refused = not relative or "\x00" in relative or "\\" in relative
    if refused or ".." in relative.split("/"):
        return None
    return relative


def pick_cache_control(relative: str) -> str:
    return IMMUTABLE_CACHE if relative.startswith("assets/") else NO_CACHE


def pick_content_type(relative: str) -> str:
    _, dot, suffix = relative.rpartition("/")[2].rpartition(".")
    return _CONTENT_TYPES.get(suffix.lower() if dot else "", _UNKNOWN_CONTENT_TYPE)


def cut_reason(reason: str) -> str:
    return keep_head_bytes(reason, CLOSE_REASON_LIMIT, _CUT_MARK)


def choose_browser_close(received: tuple[int, str] | None) -> tuple[int, str]:
    if received is None or received[0] in _UNSENDABLE_CLOSES:
        return UNREACHABLE_CLOSE, UNREACHABLE_REASON
    code, reason = received
    return code, cut_reason(reason)


@dataclass(frozen=True)
class TokenRefusal:
    message: str


@dataclass(frozen=True)
class HandshakeRefusal:
    message: str


@dataclass(frozen=True)
class Unreachable:
    pass


Refusal = TokenRefusal | HandshakeRefusal | Unreachable


def choose_refusal_close(refusal: Refusal) -> tuple[int, str]:
    match refusal:
        case TokenRefusal(message):
            return TOKEN_REFUSED_CLOSE, cut_reason(message)
        case HandshakeRefusal(message):
            return HANDSHAKE_REFUSED_CLOSE, cut_reason(message)
        case Unreachable():
            return UNREACHABLE_CLOSE, UNREACHABLE_REASON
        case _:
            assert_never(refusal)
