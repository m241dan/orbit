"""The relay's rules: the address ``--listen`` names, which ``Host`` and ``Origin`` it answers,
which file a request path names and how that file is sent, and how long a close reason may be."""

import mimetypes
from urllib.parse import unquote

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
"""The host names the relay always answers, whatever the port."""

IMMUTABLE_CACHE = "max-age=31536000, immutable"
"""How long a browser may keep a file under ``assets/``, whose names Vite hashes."""

NO_CACHE = "no-cache"
"""How a browser keeps every other file: asking again before each use."""

FRAME_OPTIONS = "DENY"
"""The ``X-Frame-Options`` on every answer: no page may frame the relay's, so none can overlay
it to trick clicks that drive orbit."""

CONTENT_SECURITY_POLICY = "frame-ancestors 'none'"
"""The ``Content-Security-Policy`` on every answer: the same refusal of framing, for browsers
that read it in place of ``X-Frame-Options``."""

CONTENT_TYPE_OPTIONS = "nosniff"
"""The ``X-Content-Type-Options`` on every answer: browsers take each ``Content-Type`` as given."""

CLOSE_REASON_LIMIT = 123
"""The most bytes, in UTF-8, a WebSocket close frame's reason may hold."""

_CUT_MARK = "…"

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


def find_asset(request_path: str) -> str | None:
    """The file, relative to the assets directory, that ``request_path`` asks for: ``index.html``
    for ``/``, else the path without its leading slashes or query; none when it, percent-decoded,
    climbs with ``..``, holds a NUL or a backslash, or is empty."""
    path = unquote(request_path.partition("?")[0])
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
    if relative.endswith(".html"):
        return "text/html; charset=utf-8"
    if relative.endswith(".js"):
        return "text/javascript"
    return mimetypes.guess_type(relative)[0] or "application/octet-stream"


def cut_reason(reason: str) -> str:
    """``reason``, cut to fit a close frame, ending in ``…`` when it was cut."""
    encoded = reason.encode()
    if len(encoded) <= CLOSE_REASON_LIMIT:
        return reason
    room = CLOSE_REASON_LIMIT - len(_CUT_MARK.encode())
    return encoded[:room].decode(errors="ignore") + _CUT_MARK
