"""The gateway's relay rules: the address ``orbit egress --listen`` names, the upstream
``--upstream`` names, the headers it passes each way, and its timeouts; and the loopback
address and path Orbit's MCP host serves on, which the host and the gateway both read."""

import ipaddress
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import SplitResult, urlsplit

MCP_LOOPBACK = "127.0.0.1"
"""The address Orbit's MCP host serves agents on its own machine at, and the only ``Host`` it
answers, on its port."""

_LOOPBACKS = frozenset({ipaddress.ip_address(MCP_LOOPBACK), ipaddress.ip_address("::1")})


def is_mcp_loopback(address: str) -> bool:
    """Whether ``address``, where a request reached Orbit's MCP host, is its machine's own
    loopback: :data:`MCP_LOOPBACK` or ``::1``, an IPv4-mapped address read as the IPv4 one it
    carries, as a socket listening on ``::`` sees one; any other address, even elsewhere in
    ``127.0.0.0/8``, and anything that isn't an address, are beyond it."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    mapped = parsed.ipv4_mapped if isinstance(parsed, ipaddress.IPv6Address) else None
    return (mapped or parsed) in _LOOPBACKS


MCP_PATH = "/mcp"
"""The path Orbit's MCP host serves on, which the gateway relays."""

IDLE_TIMEOUT = timedelta(minutes=31)
"""How long the relay waits for the upstream to send or take the next bytes of a request: past
an agent's 30-minute tool timeout, so a call Orbit holds that long is still answered."""

CONNECT_TIMEOUT = timedelta(seconds=5)
"""How long the relay waits to connect to the upstream."""

HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)
"""The headers that belong to one connection, which the relay never passes on."""

Headers = Iterable[tuple[str, str]]
"""A message's headers, by name and value, in order, names in any case."""


@dataclass(frozen=True)
class Listen:
    """The address ``host`` and ``port`` the relay listens on."""

    host: str
    port: int


@dataclass(frozen=True)
class Upstream:
    """The server the relay passes requests to: ``http://host:port``, only those for ``path``."""

    host: str
    port: int
    path: str

    @property
    def url(self) -> str:
        """The URL requests for ``path`` go to."""
        return build_http_url(self.host, self.port, self.path)

    @property
    def host_header(self) -> str:
        """The ``Host`` the relay sends: the loopback address on the upstream's port, as Orbit's
        MCP host answers only that."""
        return f"{MCP_LOOPBACK}:{self.port}"


def build_http_url(host: str, port: int, path: str) -> str:
    """The ``http`` URL of ``path`` on ``host`` at ``port``, an IPv6 ``host`` in brackets, as
    :func:`parse_upstream` reads it back."""
    return f"http://{_wrap_ipv6_host(host)}:{port}{path}"


def parse_listen(listen: str) -> Listen:
    """The address ``listen``, ``HOST:PORT`` or ``[IPV6]:PORT``, names.

    Raises :class:`ValueError` if it names no host, an IPv6 host without brackets, or no port
    from 0 to 65535.
    """
    host, _, port = listen.rpartition(":")
    bracketed = host.startswith("[") and host.endswith("]")
    hostname = host[1:-1] if bracketed else host
    if not hostname or (":" in hostname and not bracketed):
        raise ValueError(f"no host in {listen!r}")
    return Listen(hostname, _parse_port(port, listen, lowest=0))


def parse_upstream(url: str) -> Upstream:
    """The upstream ``url``, ``http://HOST:PORT/PATH``, names.

    Raises :class:`ValueError` if it isn't an ``http`` URL with a host, a port from 1 to 65535
    and an absolute path, or carries credentials, a query or a fragment.
    """
    parts = urlsplit(url)
    if parts.scheme != "http" or not parts.hostname:
        raise ValueError(f"{url!r} isn't an http:// URL with a host")
    _check_upstream_rest(parts, url)
    return Upstream(parts.hostname, _read_upstream_port(url), parts.path)


def _check_upstream_rest(parts: SplitResult, url: str) -> None:
    """Refuse ``url``, split into ``parts``, if it carries credentials, a query or a fragment,
    or has no path.

    Raises :class:`ValueError` if it does.
    """
    if parts.username is not None or parts.query or parts.fragment:
        raise ValueError(f"{url!r} carries credentials, a query or a fragment")
    if not parts.path.startswith("/"):
        raise ValueError(f"{url!r} has no path")


def _parse_port(port: str, given: str, lowest: int) -> int:
    """The port ``port``, of ``given``, an address or URL, names.

    Raises :class:`ValueError` if it isn't a number from ``lowest`` to 65535.
    """
    if not port.isdigit() or not lowest <= int(port) <= 65535:
        raise ValueError(f"no port from {lowest} to 65535 in {given!r}")
    return int(port)


def _read_upstream_port(url: str) -> int:
    """The port the upstream ``url`` names.

    Raises :class:`ValueError` if it names none from 1 to 65535.
    """
    _, _, port = urlsplit(url).netloc.rpartition(":")
    return _parse_port(port, url, lowest=1)


def _wrap_ipv6_host(host: str) -> str:
    """``host`` as a URL names it: an IPv6 address in brackets."""
    return f"[{host}]" if ":" in host else host


def build_upstream_headers(headers: Headers, upstream: Upstream) -> list[tuple[str, str]]:
    """The headers a request bearing ``headers`` carries to ``upstream``: its own, those of the
    connection left out, ``Authorization``, ``Mcp-Session-Id`` and ``Mcp-Protocol-Version``
    among them untouched, with ``Host`` set to :attr:`Upstream.host_header`."""
    return [
        ("host", upstream.host_header),
        *((name, value) for name, value in headers if not _is_dropped(name, "host")),
    ]


def build_downstream_headers(headers: Headers) -> list[tuple[str, str]]:
    """The headers an upstream's answer bearing ``headers`` carries back: its own, those of the
    connection left out."""
    return [(name, value) for name, value in headers if not _is_dropped(name)]


def _is_dropped(name: str, *also: str) -> bool:
    """Whether the header ``name`` stays behind: one of the connection's, or one of ``also``."""
    lowered = name.lower()
    return lowered in HOP_BY_HOP or lowered in also
