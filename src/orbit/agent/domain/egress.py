import ipaddress
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from urllib.parse import SplitResult, urlsplit

from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.hosts import (
    HIGHEST_PORT,
    is_host_name,
    is_host_name_or_ipv4,
    is_port,
    parse_address,
)
from orbit.agent.domain.runtimes import CLAUDE, KIRO
from orbit.protocol.transport import wrap_host

MCP_LOOPBACK = "127.0.0.1"

_LOOPBACKS = frozenset({ipaddress.ip_address(MCP_LOOPBACK), ipaddress.ip_address("::1")})


def is_mcp_loopback(address: str) -> bool:
    return parse_address(address) in _LOOPBACKS


MCP_PATH = "/mcp"

IDLE_TIMEOUT = timedelta(minutes=31)

CONNECT_TIMEOUT = timedelta(seconds=5)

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

Headers = Iterable[tuple[str, str]]


@dataclass(frozen=True)
class Listen:
    host: str
    port: int


@dataclass(frozen=True)
class Upstream:
    host: str
    port: int
    path: str

    @property
    def url(self) -> str:
        return build_http_url(self.host, self.port, self.path)

    @property
    def host_header(self) -> str:
        return f"{MCP_LOOPBACK}:{self.port}"


def build_http_url(host: str, port: int, path: str) -> str:
    return f"http://{wrap_host(host)}:{port}{path}"


def parse_listen(listen: str) -> Listen:
    """Raises :class:`ValueError` when ``listen`` isn't ``HOST:PORT`` or ``[IPV6]:PORT`` with a
    port from 0 to :data:`HIGHEST_PORT`."""
    host, _, port = listen.rpartition(":")
    bracketed = host.startswith("[") and host.endswith("]")
    hostname = host[1:-1] if bracketed else host
    if not hostname or (":" in hostname and not bracketed):
        raise ValueError(f"no host in {listen!r}")
    return Listen(hostname, _parse_port(port, listen, lowest=0))


def parse_upstream(url: str) -> Upstream:
    """Raises :class:`ValueError` when ``url`` isn't ``http://HOST:PORT/PATH``, or carries
    credentials, a query or a fragment."""
    parts = urlsplit(url)
    if parts.scheme != "http" or not parts.hostname:
        raise ValueError(f"{url!r} isn't an http:// URL with a host")
    _check_upstream_rest(parts, url)
    return Upstream(parts.hostname, _read_upstream_port(url), parts.path)


def _check_upstream_rest(parts: SplitResult, url: str) -> None:
    if parts.username is not None or parts.query or parts.fragment:
        raise ValueError(f"{url!r} carries credentials, a query or a fragment")
    if not parts.path.startswith("/"):
        raise ValueError(f"{url!r} has no path")


def _parse_port(port: str, given: str, lowest: int) -> int:
    if not port.isdigit() or not is_port(int(port), lowest):
        raise ValueError(f"no port from {lowest} to {HIGHEST_PORT} in {given!r}")
    return int(port)


def _read_upstream_port(url: str) -> int:
    _, _, port = urlsplit(url).netloc.rpartition(":")
    return _parse_port(port, url, lowest=1)


def build_upstream_headers(headers: Headers, upstream: Upstream) -> list[tuple[str, str]]:
    return [
        ("host", upstream.host_header),
        *((name, value) for name, value in headers if not _is_dropped(name, "host")),
    ]


def build_downstream_headers(headers: Headers) -> list[tuple[str, str]]:
    return [(name, value) for name, value in headers if not _is_dropped(name)]


def _is_dropped(name: str, *also: str) -> bool:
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


@dataclass(frozen=True)
class EgressOpen:
    pass


@dataclass(frozen=True)
class EgressList:
    """A workspace's runs may reach only ``hosts``, lowercase and without a trailing dot, as
    :func:`list_egress` folds them; the ``mirrors`` among them at a private address too."""

    hosts: frozenset[str]
    mirrors: frozenset[str] = frozenset()


type Egress = EgressOpen | EgressList


def find_remote_host(url: str) -> str | None:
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
    return EgressList(
        frozenset(_fold_host(host) for host in hosts),
        frozenset(_fold_host(mirror) for mirror in mirrors),
    )


def _list_runtime_hosts(runtimes: Iterable[str]) -> tuple[str, ...]:
    return tuple(host for runtime in runtimes for host in RUNTIME_HOSTS.get(runtime, ()))


def _list_mode_hosts(settings: HabitatSettings, record_hosts: Iterable[str]) -> tuple[str, ...]:
    if settings.network == "allow-list":
        return (*settings.public_registries, *record_hosts)
    return settings.mirror_hosts


def _is_kept_open(settings: HabitatSettings, workspace_id: str) -> bool:
    return settings.network == "allow-list" and workspace_id in settings.open_network


def is_allowed(egress: Egress, host: str) -> bool:
    return isinstance(egress, EgressOpen) or _fold_host(host) in egress.hosts


def is_fetch_blocked(blocked: Collection[str], host: str) -> bool:
    name = _fold_host(host)
    return any(
        name == entry or name.endswith(f".{entry}")
        for entry in (_fold_host(item) for item in blocked)
    )


def _fold_host(host: str) -> str:
    return host.lower().removesuffix(".")


PROXY_CONNECT_TIMEOUT = timedelta(seconds=10)

HTTPS_PORT = 443

REFUSED_PATH = "/egress/refused"


@dataclass(frozen=True)
class NetworkEgress:
    subnet: ipaddress.IPv4Network
    workspace_id: str
    egress: Egress


@dataclass(frozen=True)
class GatewayAllowances:
    report_token: str
    networks: tuple[NetworkEgress, ...]


class AddressReach(Enum):
    PUBLIC = "public"
    PRIVATE = "private"


@dataclass(frozen=True)
class ConnectAllowed:
    host: str
    reach: AddressReach = AddressReach.PUBLIC


@dataclass(frozen=True)
class ConnectRefused:
    host: str | None


type ConnectCheck = ConnectAllowed | ConnectRefused


def check_connect(
    allowances: GatewayAllowances | None, client_address: str, request_line: str
) -> ConnectCheck:
    host = _read_connect_host(request_line)
    if host is None:
        return ConnectRefused(None)
    network = find_client_network(allowances, client_address)
    if network is None or not is_allowed(network.egress, host):
        return ConnectRefused(host)
    return ConnectAllowed(host, _choose_reach(network.egress, host))


def _choose_reach(egress: Egress, host: str) -> AddressReach:
    mirrored = isinstance(egress, EgressList) and host in egress.mirrors
    return AddressReach.PRIVATE if mirrored else AddressReach.PUBLIC


def _read_connect_host(request_line: str) -> str | None:
    parts = request_line.split(" ")
    if len(parts) != 3 or parts[0] != "CONNECT" or not parts[2].startswith("HTTP/1."):
        return None
    named, _, port = parts[1].rpartition(":")
    host = _fold_host(named)
    if port != str(HTTPS_PORT) or not is_host_name_or_ipv4(host):
        return None
    return host


def find_client_network(
    allowances: GatewayAllowances | None, client_address: str
) -> NetworkEgress | None:
    address = _read_ipv4(client_address)
    if allowances is None or address is None:
        return None
    return next((each for each in allowances.networks if address in each.subnet), None)


def _read_ipv4(address: str) -> ipaddress.IPv4Address | None:
    parsed = parse_address(address)
    return parsed if isinstance(parsed, ipaddress.IPv4Address) else None


def is_public_address(address: str) -> bool:
    judged = parse_address(address)
    return judged is not None and judged.is_global and not judged.is_multicast


def is_reachable_address(address: str, reach: AddressReach) -> bool:
    if is_public_address(address):
        return True
    return reach is AddressReach.PRIVATE and _is_private_unicast(address)


_RFC6598_SHARED_NETWORK = ipaddress.ip_network("100.64.0.0/10")


def _is_private_unicast(address: str) -> bool:
    judged = parse_address(address)
    if judged is None:
        return False
    excluded = (
        judged.is_loopback,
        judged.is_link_local,
        judged.is_multicast,
        judged.is_unspecified,
    )
    return (judged.is_private or judged in _RFC6598_SHARED_NETWORK) and not any(excluded)
