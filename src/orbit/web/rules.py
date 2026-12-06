"""The relay's rules: the address ``--listen`` names, which ``Host`` and ``Origin`` it answers,
what each request gets, which file a request path names and how that file is sent, and how the
browser's WebSocket is closed, after the upstream closed or when none could be opened."""

from dataclasses import dataclass
from typing import assert_never
from urllib.parse import unquote

from orbit.web.closes import (
    HANDSHAKE_REFUSED_CLOSE,
    TOKEN_REFUSED_CLOSE,
    UNREACHABLE_CLOSE,
    UNREACHABLE_REASON,
)

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
"""The host names the relay always answers, whatever the port."""

IMMUTABLE_CACHE = "max-age=31536000, immutable"
"""How long a browser may keep a file under ``assets/``, whose names Vite hashes."""

NO_CACHE = "no-cache"
"""How a browser keeps every other file: asking again before each use."""

FRAME_OPTIONS = "DENY"
"""The ``X-Frame-Options`` on every answer: no page may frame the relay's, so none can overlay
it to trick clicks that drive orbit."""

CONTENT_SECURITY_POLICY = "frame-ancestors 'none'; img-src 'self' data:"
"""The ``Content-Security-Policy`` on every answer: the same refusal of framing, for browsers
that read it in place of ``X-Frame-Options``, and images only from the relay itself or inline,
so nothing an agent writes can make the page fetch a remote URL."""

CONTENT_TYPE_OPTIONS = "nosniff"
"""The ``X-Content-Type-Options`` on every answer: browsers take each ``Content-Type`` as given."""

CLOSE_REASON_LIMIT = 123
"""The most bytes, in UTF-8, a WebSocket close frame's reason may hold."""

_CUT_MARK = "…"

_UNSENDABLE_CLOSES = frozenset({1005, 1006, 1015})
"""Close codes that name no close frame, so the relay can't pass them on."""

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
"""The ``Content-Type`` of each file suffix a Vite build holds."""

_UNKNOWN_CONTENT_TYPE = "application/octet-stream"

_MAX_PORT = 65535


def parse_listen(listen: str) -> tuple[str, int]:
    """The host and port ``listen``, ``HOST:PORT`` or ``[IPV6]:PORT``, names, the host without
    its brackets.

    Raises :class:`ValueError` if it names no host, an IPv6 host without brackets, or no port
    from 0 to 65535.
    """
    host, _, port = listen.rpartition(":")
    return _parse_listen_host(host, listen), _parse_listen_port(port, listen)


def _parse_listen_host(host: str, listen: str) -> str:
    """The host ``host``, of ``listen``, names, without its brackets.

    Raises :class:`ValueError` if it's empty, or an IPv6 address without brackets.
    """
    bracketed = host.startswith("[") and host.endswith("]")
    hostname = host[1:-1] if bracketed else host
    if not hostname or (":" in hostname and not bracketed):
        raise ValueError(f"no host in {listen}")
    return hostname


def _parse_listen_port(port: str, listen: str) -> int:
    """The port ``port``, of ``listen``, names.

    Raises :class:`ValueError` if it isn't a number from 0 to 65535.
    """
    if not (port.isascii() and port.isdecimal()) or int(port) > _MAX_PORT:
        raise ValueError(f"no port from 0 to {_MAX_PORT} in {listen}")
    return int(port)


def is_host_accepted(host_header: str | None, allowed: frozenset[str]) -> bool:
    """Whether the hostname of ``host_header``, its port ignored, names loopback or one of
    ``allowed``, compared without case; false when there's no header."""
    if host_header is None:
        return False
    hostname = _find_hostname(host_header)
    return hostname in LOOPBACK_HOSTS or hostname in {name.lower() for name in allowed}


def _find_hostname(host_header: str) -> str:
    """The hostname in ``host_header``, lower-cased, without its port or an IPv6 address's
    brackets."""
    if host_header.startswith("["):
        return host_header[1:].partition("]")[0].lower()
    return host_header.partition(":")[0].lower()


def is_origin_accepted(host_header: str | None, origin_header: str | None) -> bool:
    """Whether ``origin_header`` is the origin of ``host_header`` exactly, same host and port,
    over HTTP or HTTPS; false when either is missing."""
    if host_header is None or origin_header is None:
        return False
    return origin_header in {f"http://{host_header}", f"https://{host_header}"}


@dataclass(frozen=True)
class Forbidden:
    """The request is refused: its ``Host`` isn't answered, or ``/ws`` came from another
    ``Origin``."""


@dataclass(frozen=True)
class Health:
    """The request asks whether the relay is up."""


@dataclass(frozen=True)
class Config:
    """The request asks for ``/config.json``."""


@dataclass(frozen=True)
class MethodNotAllowed:
    """The request asks for a file with a method other than ``GET``."""


@dataclass(frozen=True)
class Asset:
    """The request asks for the file at ``relative`` under the assets directory."""

    relative: str


@dataclass(frozen=True)
class NotFound:
    """The request names no file the relay may send."""


@dataclass(frozen=True)
class Upgrade:
    """The request may upgrade to a WebSocket; ``linked`` says whether the browser connected
    before."""

    linked: bool


RequestDecision = Forbidden | Health | Config | MethodNotAllowed | Asset | NotFound | Upgrade
"""What the relay does with a request."""


@dataclass(frozen=True)
class RequestHeaders:
    """The request's ``host`` and ``origin`` headers, each none when missing or repeated."""

    host: str | None
    origin: str | None


def decide_request(
    method: str, request_path: str, headers: RequestHeaders, allowed: frozenset[str]
) -> RequestDecision:
    """What a ``method`` request for ``request_path`` with ``headers`` gets from a relay
    answering loopback and ``allowed``: refused for another ``Host``, then ``/ws`` upgraded only
    from the host's own ``Origin``, ``/healthz`` and ``/config.json`` answered whatever the
    method, and a file only to ``GET``."""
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
    """What a ``method`` request for the file ``route`` names gets."""
    if method != "GET":
        return MethodNotAllowed()
    relative = find_asset(route)
    return NotFound() if relative is None else Asset(relative)


def _decide_upgrade(headers: RequestHeaders, query: str) -> Upgrade | Forbidden:
    """What a ``/ws`` request with ``headers`` and ``query`` gets: an upgrade, linked when the
    query holds ``linked=1``, from the host's own ``Origin``, else refused."""
    if not is_origin_accepted(headers.host, headers.origin):
        return Forbidden()
    return Upgrade(linked="linked=1" in query.split("&"))


def find_asset(route: str) -> str | None:
    """The file, relative to the assets directory, that ``route``, a request path without its
    query, asks for: ``index.html`` for ``/``, else the path without its leading slashes; none
    when it, percent-decoded, climbs with ``..``, holds a NUL or a backslash, or is empty."""
    path = unquote(route)
    if path == "/":
        return "index.html"
    relative = path.lstrip("/")
    refused = not relative or "\x00" in relative or "\\" in relative
    if refused or ".." in relative.split("/"):
        return None
    return relative


def pick_cache_control(relative: str) -> str:
    """The ``Cache-Control`` the file at ``relative`` is sent with."""
    return IMMUTABLE_CACHE if relative.startswith("assets/") else NO_CACHE


def pick_content_type(relative: str) -> str:
    """The ``Content-Type`` the file at ``relative`` is sent with."""
    _, dot, suffix = relative.rpartition("/")[2].rpartition(".")
    return _CONTENT_TYPES.get(suffix.lower() if dot else "", _UNKNOWN_CONTENT_TYPE)


def cut_reason(reason: str) -> str:
    """``reason``, cut to fit a close frame, ending in ``…`` when it was cut."""
    encoded = reason.encode()
    if len(encoded) <= CLOSE_REASON_LIMIT:
        return reason
    room = CLOSE_REASON_LIMIT - len(_CUT_MARK.encode())
    return encoded[:room].decode(errors="ignore") + _CUT_MARK


def choose_browser_close(received: tuple[int, str] | None) -> tuple[int, str]:
    """The code and reason to close the browser with after the upstream closed with
    ``received``, its close frame's code and reason: the same, the reason cut to fit, or
    unreachable when there was none the relay can pass on."""
    if received is None or received[0] in _UNSENDABLE_CLOSES:
        return UNREACHABLE_CLOSE, UNREACHABLE_REASON
    code, reason = received
    return code, cut_reason(reason)


@dataclass(frozen=True)
class TokenRefusal:
    """The control plane turned the token away, or the token file can't be read, as
    ``message`` says."""

    message: str


@dataclass(frozen=True)
class HandshakeRefusal:
    """The connection can't be made safely as asked, as ``message`` says, with the fix."""

    message: str


@dataclass(frozen=True)
class Unreachable:
    """The control plane couldn't be reached."""


Refusal = TokenRefusal | HandshakeRefusal | Unreachable
"""Why no upstream could be opened for a browser."""


def choose_refusal_close(refusal: Refusal) -> tuple[int, str]:
    """The code and reason to close the browser with when no upstream could be opened, for
    ``refusal``: its message cut to fit, or the fixed unreachable reason."""
    match refusal:
        case TokenRefusal(message):
            return TOKEN_REFUSED_CLOSE, cut_reason(message)
        case HandshakeRefusal(message):
            return HANDSHAKE_REFUSED_CLOSE, cut_reason(message)
        case Unreachable():
            return UNREACHABLE_CLOSE, UNREACHABLE_REASON
        case _:
            assert_never(refusal)
