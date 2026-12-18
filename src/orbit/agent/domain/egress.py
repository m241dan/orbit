"""The gateway's relay rules: the address ``orbit egress --listen`` names, the upstream
``--upstream`` names, the headers it passes each way, and its timeouts; the loopback address
and path Orbit's MCP host serves on, which the host and the gateway both read; the hosts each
workspace's runs may reach, and those ``fetch_page`` refuses; and the gateway's proxy's rules:
which ``CONNECT`` it carries on, for which run network, to which addresses."""

import ipaddress
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from urllib.parse import SplitResult, urlsplit

from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.hosts import is_host_name, is_port, unwrap_ipv4_mapped
from orbit.agent.domain.runtimes import CLAUDE, KIRO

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
    return unwrap_ipv4_mapped(parsed) in _LOOPBACKS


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
    if not port.isdigit() or not is_port(int(port), lowest):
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


RUNTIME_HOSTS: Mapping[str, tuple[str, ...]] = {
    CLAUDE: ("api.anthropic.com", "platform.claude.com"),
    KIRO: (
        "runtime.us-east-1.kiro.dev",
        "q.us-east-1.amazonaws.com",
        "management.us-east-1.kiro.dev",
        "prod.us-east-1.auth.desktop.kiro.dev",
        "app.kiro.dev",
        "assets.app.kiro.dev",
        "oidc.us-east-1.amazonaws.com",
    ),
}
"""The hosts each runtime needs, by its name, which its runs may reach in every network mode;
exact names, never wildcards, so no other host under the same domain is reachable."""


@dataclass(frozen=True)
class EgressOpen:
    """A workspace's runs may reach any host."""


@dataclass(frozen=True)
class EgressList:
    """A workspace's runs may reach only ``hosts``, lowercase host names without a trailing dot,
    as :func:`list_egress` builds it; the ``mirrors`` among them, the owner's, at a private
    address as well as a public one."""

    hosts: frozenset[str]
    mirrors: frozenset[str] = frozenset()


type Egress = EgressOpen | EgressList
"""What a workspace's runs may reach: any host, or a list of them."""


def find_remote_host(url: str) -> str | None:
    """The host of ``url``, a repository's remote, lowercase, if it's an ``https`` URL, with or
    without user info and port; none for any other scheme, an SSH ``host:path``, a local path
    or anything that isn't a URL."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = parts.hostname
    if parts.scheme != "https" or not host or not is_host_name(host):
        return None
    return host


def choose_egress(
    settings: HabitatSettings,
    workspace_id: str,
    record_hosts: Iterable[str],
    remote_host: str | None,
    runtimes: Iterable[str],
) -> Egress:
    """What the workspace ``workspace_id``'s runs may reach, as ``settings``' network mode says:
    any host in ``open``, and in ``allow-list`` for a workspace kept ``open_network``; else the
    hosts of the ``runtimes`` its roles use, the ``remote_host`` of its ``origin``, if any, and
    in ``allow-list`` the public registries and its habitat's ``record_hosts``, in
    ``mirrors-only`` the mirror hosts."""
    if settings.network == "open" or _is_kept_open(settings, workspace_id):
        return EgressOpen()
    remote_hosts = () if remote_host is None else (remote_host,)
    hosts = (
        *_list_runtime_hosts(runtimes),
        *remote_hosts,
        *_list_mode_hosts(settings, record_hosts),
    )
    mirrors = settings.mirror_hosts if settings.network == "mirrors-only" else ()
    return list_egress(hosts, mirrors)


def list_egress(hosts: Iterable[str], mirrors: Iterable[str] = ()) -> EgressList:
    """The list letting runs reach only ``hosts``, ``mirrors`` among them at a private address
    too, each folded as :func:`is_allowed` compares hosts: lowercase, without a trailing dot."""
    return EgressList(
        frozenset(_fold_host(host) for host in hosts),
        frozenset(_fold_host(mirror) for mirror in mirrors),
    )


def _list_runtime_hosts(runtimes: Iterable[str]) -> tuple[str, ...]:
    """The hosts every one of ``runtimes`` needs, none for one orbit doesn't know."""
    return tuple(host for runtime in runtimes for host in RUNTIME_HOSTS.get(runtime, ()))


def _list_mode_hosts(settings: HabitatSettings, record_hosts: Iterable[str]) -> tuple[str, ...]:
    """The hosts ``settings``' list mode adds: in ``allow-list`` the public registries and the
    habitat's ``record_hosts``, in ``mirrors-only`` the mirror hosts."""
    if settings.network == "allow-list":
        return (*settings.public_registries, *record_hosts)
    return settings.mirror_hosts


def _is_kept_open(settings: HabitatSettings, workspace_id: str) -> bool:
    """Whether ``settings`` keep the workspace ``workspace_id`` open: it's in ``open_network``
    and the mode is ``allow-list``, as ``mirrors-only`` ignores it."""
    return settings.network == "allow-list" and workspace_id in settings.open_network


def is_allowed(egress: Egress, host: str) -> bool:
    """Whether ``egress`` lets runs reach ``host``: any host when it's open, else only one it
    lists, in any case, a trailing dot ignored."""
    return isinstance(egress, EgressOpen) or _fold_host(host) in egress.hosts


def is_fetch_blocked(blocked: Collection[str], host: str) -> bool:
    """Whether ``fetch_page`` refuses ``host`` as the owner's ``blocked`` hosts say: it is one
    of them, or under one, ending in ``.`` and it, in any case, a trailing dot ignored."""
    name = _fold_host(host)
    return any(
        name == entry or name.endswith(f".{entry}")
        for entry in (_fold_host(item) for item in blocked)
    )


def _fold_host(host: str) -> str:
    """``host`` as hosts are compared: lowercase, without a trailing dot."""
    return host.lower().removesuffix(".")


PROXY_CONNECT_TIMEOUT = timedelta(seconds=10)
"""How long the gateway's proxy waits to connect to the host a ``CONNECT`` names, and for a
client to send its request."""

HTTPS_PORT = 443
"""The only port the gateway's proxy connects to: HTTPS's."""

REFUSED_PATH = "/egress/refused"
"""The path on ``orbit serve``'s MCP host the gateway reports each refused host to."""


@dataclass(frozen=True)
class NetworkEgress:
    """What the runs on the workspace ``workspace_id``'s run network, ``subnet``, may reach,
    ``egress``."""

    subnet: ipaddress.IPv4Network
    workspace_id: str
    egress: Egress


@dataclass(frozen=True)
class GatewayAllowances:
    """What the gateway's proxy allows each run network, ``networks``, and the token it reports
    refusals to ``orbit serve`` with, ``report_token``."""

    report_token: str
    networks: tuple[NetworkEgress, ...]


class AddressReach(Enum):
    """Which addresses the proxy may connect a host at: public ones alone, or, for a mirror the
    owner named, private ones too."""

    PUBLIC = "public"
    PRIVATE = "private"


@dataclass(frozen=True)
class ConnectAllowed:
    """A ``CONNECT`` the proxy carries on: to ``host`` on :data:`HTTPS_PORT`, once it resolves
    only to addresses ``reach`` allows."""

    host: str
    reach: AddressReach = AddressReach.PUBLIC


@dataclass(frozen=True)
class ConnectRefused:
    """A request the proxy answers 403, reporting ``host`` to ``orbit serve`` when the client's
    list refused it, none for a request that isn't a ``CONNECT`` to :data:`HTTPS_PORT`."""

    host: str | None


type ConnectCheck = ConnectAllowed | ConnectRefused
"""Whether the proxy carries a request on."""


def check_connect(
    allowances: GatewayAllowances | None, client_address: str, request_line: str
) -> ConnectCheck:
    """Whether the proxy carries on the request whose first line is ``request_line``, from
    ``client_address``, as ``allowances``, none before the runner wrote any, say: only a
    ``CONNECT`` naming a host and :data:`HTTPS_PORT`, from an address on a run network whose
    list allows that host, at a private address too when the list names it a mirror; a host
    refused by its list, or from an address on no run network, is reported."""
    host = _read_connect_host(request_line)
    if host is None:
        return ConnectRefused(None)
    network = find_client_network(allowances, client_address)
    if network is None or not is_allowed(network.egress, host):
        return ConnectRefused(host)
    return ConnectAllowed(host, _choose_reach(network.egress, host))


def _choose_reach(egress: Egress, host: str) -> AddressReach:
    """Which addresses ``host``, allowed by ``egress``, may be reached at: private ones too for
    a mirror it lists."""
    mirrored = isinstance(egress, EgressList) and host in egress.mirrors
    return AddressReach.PRIVATE if mirrored else AddressReach.PUBLIC


def _read_connect_host(request_line: str) -> str | None:
    """The host ``request_line`` asks to ``CONNECT`` to on :data:`HTTPS_PORT`, folded as
    :func:`is_allowed` compares hosts; none for any other method, port or target, or a host
    that's neither a host name nor an IPv4 address."""
    parts = request_line.split(" ")
    if len(parts) != 3 or parts[0] != "CONNECT" or not parts[2].startswith("HTTP/1."):
        return None
    named, _, port = parts[1].rpartition(":")
    host = _fold_host(named)
    if port != str(HTTPS_PORT) or not _is_connect_host(host):
        return None
    return host


def _is_connect_host(host: str) -> bool:
    """Whether ``host`` is a host name or an IPv4 address."""
    try:
        return isinstance(ipaddress.ip_address(host), ipaddress.IPv4Address)
    except ValueError:
        return is_host_name(host)


def find_client_network(
    allowances: GatewayAllowances | None, client_address: str
) -> NetworkEgress | None:
    """The run network of ``allowances`` whose subnet holds ``client_address``, an IPv4-mapped
    one read as the IPv4 address it carries; none for an address on none, or that isn't an
    address."""
    address = _read_ipv4(client_address)
    if allowances is None or address is None:
        return None
    return next((each for each in allowances.networks if address in each.subnet), None)


def _read_ipv4(address: str) -> ipaddress.IPv4Address | None:
    """The IPv4 address ``address`` is, or carries mapped into IPv6; none otherwise."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return None
    if isinstance(parsed, ipaddress.IPv6Address):
        return parsed.ipv4_mapped
    return parsed


def is_public_address(address: str) -> bool:
    """Whether ``address`` is one the proxy may connect to: a globally reachable address, not
    private, loopback, link-local, shared or reserved, an IPv4-mapped one judged as the IPv4
    address it carries; anything that isn't an address is not."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    judged = unwrap_ipv4_mapped(parsed)
    return judged.is_global and not judged.is_multicast


def is_reachable_address(address: str, reach: AddressReach) -> bool:
    """Whether the proxy may connect to ``address`` as ``reach`` says: a public address, and for
    :attr:`AddressReach.PRIVATE` a private or shared (``100.64.0.0/10``) one too, but never a
    loopback, link-local, multicast or unspecified one, an IPv4-mapped one judged as the IPv4
    address it carries."""
    if is_public_address(address):
        return True
    return reach is AddressReach.PRIVATE and _is_private_unicast(address)


# RFC 6598's shared address space, of carrier-grade NAT and every Tailscale node, which
# ``ipaddress`` counts neither private nor global.
_SHARED_NETWORK = ipaddress.ip_network("100.64.0.0/10")


def _is_private_unicast(address: str) -> bool:
    """Whether ``address`` is a private or shared one a host on the owner's network may have:
    not loopback, link-local, multicast or unspecified; anything that isn't an address is not."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    judged = unwrap_ipv4_mapped(parsed)
    excluded = (
        judged.is_loopback,
        judged.is_link_local,
        judged.is_multicast,
        judged.is_unspecified,
    )
    return (judged.is_private or judged in _SHARED_NETWORK) and not any(excluded)
