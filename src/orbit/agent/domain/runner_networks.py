"""The runner's networks and its gateway: the routed egress network and each workspace's
internal run network it creates, with subnets from its pool, and removes once the workspace is
purged, the one gateway container that relays the runs' MCP requests to ``orbit serve``, and
the Podman arguments for each, so no argument comes from anywhere but the request and the
runner's own options."""

import ipaddress
import itertools
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from ipaddress import IPv4Network
from typing import assert_never

from orbit.agent.domain.containers import RUNNER_LABEL, WORKSPACE_LABEL, RunNetwork
from orbit.agent.domain.egress import (
    MCP_PATH,
    Egress,
    EgressOpen,
    GatewayAllowances,
    NetworkEgress,
    build_http_url,
)

DEFAULT_RUN_SUBNETS = IPv4Network("10.213.0.0/16")
"""The pool the runner's networks take their subnets from, unless ``--run-subnets`` names
another."""

NETWORK_PREFIX_LENGTH = 24
"""The size of each network's subnet: a /24 of the pool."""

EGRESS_PREFIX = "orbit-egress-"
"""What the name of a runner's egress network starts with, its runner's id following."""

RUN_PREFIX = "orbit-run-"
"""What the name of a workspace's run network starts with, its runner's id and its workspace's
id following, joined by a ``-`` no runner's id holds, so runners sharing a Podman, or a runner
restarted under another id, name no network twice."""

GATEWAY_PREFIX = "orbit-gateway-"
"""What the name of a runner's gateway container starts with, its runner's id following."""

NETWORK_LABEL = "orbit.network"
"""The label on each network a runner creates, saying which kind it is."""

GATEWAY_LABEL = "orbit.gateway"
"""The label on a runner's gateway container, its value the URL it relays to."""

GATEWAY_PORT = 8080
"""The port the gateway relays from, on every network it's on."""

PROXY_PORT = 3128
"""The port the gateway's HTTPS proxy listens on, on every network it's on."""

ALLOW_FILE = "/tmp/orbit-gateway-allow.json"
"""Where in the gateway's container the runner writes what its proxy allows each run network,
and the token it reports refusals with, so neither is on its command line."""

# Writes its stdin to the file ``$1`` names, whole: to a file beside it first, then moved over
# it, so the gateway never reads half of it.
WRITE_ALLOW_FILE = 'cat > "$1.new" && mv "$1.new" "$1"'

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
"""What a workspace's id may be to name a network: one word Podman takes as a name."""

_RUNNER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.]*")
"""What a runner's id may be to name a network or container: one word Podman takes as a name,
without the ``-`` that ends it in a run network's name, so runner ``a``'s run network for the
workspace ``b-W`` and runner ``a-b``'s for ``W`` aren't both ``orbit-run-a-b-W``."""

_HOST_NAME = re.compile(
    r"[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*"
)
"""What the gateway's upstream host may be when it isn't an IP address: a DNS name."""


@dataclass(frozen=True)
class GatewaySettings:
    """The runner's own options for its networks and gateway: the gateway's ``image``, none
    when it runs no gateway, and the pool its networks' subnets come from, ``run_subnets``."""

    image: str | None = None
    run_subnets: IPv4Network = DEFAULT_RUN_SUBNETS


class NetworkKind(Enum):
    """Which of a runner's networks one is: its routed egress network, or a workspace's
    internal run network."""

    EGRESS = "egress"
    RUN = "run"


@dataclass(frozen=True)
class ListedNetwork:
    """A network as ``podman network ls`` lists it: its ``name``, ``labels`` and ``subnets``."""

    name: str
    labels: Mapping[str, str]
    subnets: tuple[str, ...]


@dataclass(frozen=True)
class NetworkCreation:
    """A network to create: ``name``, labelled ``labels``, on ``subnet``, internal for a run
    network, ``kind``."""

    name: str
    kind: NetworkKind
    labels: Mapping[str, str]
    subnet: IPv4Network


@dataclass(frozen=True)
class ListedGateway:
    """A gateway container as ``podman ps`` lists it: its ``container_id``, the ``upstream``
    its label names, its ``state`` and the ``networks`` it's on."""

    container_id: str
    upstream: str
    state: str
    networks: tuple[str, ...]


@dataclass(frozen=True)
class GatewayTarget:
    """What a gateway is asked for: relaying to ``orbit serve`` at ``upstream_host`` on
    ``upstream_port``, reachable from the run network of the workspace ``workspace_id``, its
    proxy letting that network's runs reach ``egress`` and reporting refusals with
    ``report_token``, none when empty."""

    upstream_host: str
    upstream_port: int
    workspace_id: str
    egress: Egress = field(default_factory=EgressOpen)
    report_token: str = ""

    @property
    def upstream(self) -> str:
        """The URL the gateway relays to."""
        return build_http_url(self.upstream_host, self.upstream_port, MCP_PATH)


@dataclass(frozen=True)
class GatewayAccepted:
    """The runner may start or reuse its gateway for the request."""


@dataclass(frozen=True)
class GatewayRefused:
    """The runner won't start a gateway for the request, for ``reason``."""

    reason: str


GatewayCheck = GatewayAccepted | GatewayRefused
"""Whether the runner accepts a request for its gateway."""


@dataclass(frozen=True)
class GatewayReady:
    """The gateway runs, relaying to the upstream asked for, on the run network asked for."""


@dataclass(frozen=True)
class GatewayConnect:
    """The gateway ``container_id`` runs, relaying to the upstream asked for, but isn't on the
    run network asked for yet."""

    container_id: str


@dataclass(frozen=True)
class GatewayStart:
    """A gateway must start on ``networks``, the egress network first, having removed the
    containers ``removed``: one stopped, or relaying elsewhere."""

    removed: tuple[str, ...]
    networks: tuple[str, ...]


GatewayStep = GatewayReady | GatewayConnect | GatewayStart
"""What the runner does to have its gateway ready for a request."""


def parse_run_subnets(pool: str) -> IPv4Network:
    """The pool ``pool``, an IPv4 CIDR such as ``10.213.0.0/16``, names.

    Raises :class:`ValueError` if it isn't one, or holds fewer than two /24s: the egress
    network's and one run network's.
    """
    network = IPv4Network(pool)
    if network.prefixlen > NETWORK_PREFIX_LENGTH - 1:
        raise ValueError(f"{pool} holds fewer than two /{NETWORK_PREFIX_LENGTH}s")
    return network


def name_egress_network(runner_id: str) -> str:
    """The name of runner ``runner_id``'s egress network."""
    return f"{EGRESS_PREFIX}{runner_id}"


def name_run_network(runner_id: str, workspace_id: str) -> str:
    """The name of runner ``runner_id``'s run network for the workspace ``workspace_id``."""
    return f"{_name_run_networks(runner_id)}{workspace_id}"


def _name_run_networks(runner_id: str) -> str:
    """What the name of each of runner ``runner_id``'s run networks starts with."""
    return f"{RUN_PREFIX}{runner_id}-"


def name_gateway(runner_id: str) -> str:
    """The name of runner ``runner_id``'s gateway container, which the run networks' DNS
    resolves."""
    return f"{GATEWAY_PREFIX}{runner_id}"


def build_gateway_url(runner_id: str) -> str:
    """The MCP URL runs reach orbit at through runner ``runner_id``'s gateway."""
    return build_http_url(name_gateway(runner_id), GATEWAY_PORT, MCP_PATH)


def check_runner_id(runner_id: str) -> tuple[str, ...]:
    """Why ``runner_id`` names no runner's network or container, if it doesn't: it isn't
    one word Podman takes as a name without a ``-``."""
    if _RUNNER_ID.fullmatch(runner_id):
        return ()
    return (f"the runner's id {runner_id!r} isn't {_RUNNER_ID.pattern}",)


def check_run_network(network: RunNetwork, runner_id: str) -> tuple[str, ...]:
    """Why a container of runner ``runner_id`` may not join ``network``, if it may not: the
    runner's id or the workspace's names no network."""
    return (
        *check_runner_id(runner_id),
        *(
            (f"the run network's workspace id {network.workspace_id!r} isn't {_NAME.pattern}",)
            if not _NAME.fullmatch(network.workspace_id)
            else ()
        ),
    )


def check_gateway(request: GatewayTarget, image: str | None, runner_id: str) -> GatewayCheck:
    """Whether runner ``runner_id``, given the gateway image ``image`` or none, accepts
    ``request``; refused, the reason names the first offender."""
    reasons = (
        *_check_image(image),
        *check_run_network(RunNetwork(request.workspace_id), runner_id),
        *_check_upstream(request),
    )
    return GatewayRefused(reasons[0]) if reasons else GatewayAccepted()


def _check_image(image: str | None) -> tuple[str, ...]:
    """Why the gateway image ``image`` is refused, if it is: none was given, or it could be read
    as an option."""
    if image is None:
        return ("the runner was started without --gateway-image, so it runs no gateway",)
    if not image or image.startswith("-"):
        return (f"the gateway image {image!r} is empty or could be read as an option",)
    return ()


def _check_upstream(request: GatewayTarget) -> tuple[str, ...]:
    """Why ``request``'s upstream is refused, if it is: a host that's neither a DNS name nor an
    IP address, or a port outside 1 to 65535."""
    return (
        *(
            (f"the upstream host {request.upstream_host!r} isn't a host name or IP address",)
            if not _is_host(request.upstream_host)
            else ()
        ),
        *(
            (f"the upstream port {request.upstream_port} isn't from 1 to 65535",)
            if not 1 <= request.upstream_port <= 65535
            else ()
        ),
    )


def _is_host(host: str) -> bool:
    """Whether ``host`` is a DNS name or an IP address."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return _HOST_NAME.fullmatch(host) is not None
    return True


def label_network(kind: NetworkKind, runner_id: str, workspace_id: str = "") -> dict[str, str]:
    """The labels of runner ``runner_id``'s network of ``kind``, a run network's naming its
    workspace ``workspace_id``."""
    return {
        RUNNER_LABEL: runner_id,
        NETWORK_LABEL: kind.value,
        **({WORKSPACE_LABEL: workspace_id} if kind is NetworkKind.RUN else {}),
    }


@dataclass(frozen=True)
class SubnetsExhausted:
    """The pool ``pool`` has no /24 left for a network."""

    pool: IPv4Network

    @property
    def reason(self) -> str:
        """Why the network can't be created."""
        return f"the run subnets {self.pool} have no /{NETWORK_PREFIX_LENGTH} left for a network"


@dataclass(frozen=True)
class NetworkClash:
    """A network named ``name``, as one the runner would create, is there with other labels:
    one left by another runner, or made by hand."""

    name: str

    @property
    def reason(self) -> str:
        """Why the network can't be created."""
        return (
            f"the network {self.name} is already there with labels other than this runner's,"
            " so it belongs to something else; remove it so the runner can create its own"
        )


NetworkPlan = tuple[NetworkCreation, ...] | SubnetsExhausted | NetworkClash
"""The networks a runner creates, or why it can't."""


def choose_network_creations(
    pool: IPv4Network, networks: Sequence[ListedNetwork], runner_id: str, workspace_id: str
) -> NetworkPlan:
    """The networks runner ``runner_id`` creates, with ``networks`` already there, so it has its
    egress network and the workspace ``workspace_id``'s run network: each one not found by its
    name and labels, on the first /24 of ``pool`` that neither a network there nor the other
    one created overlaps; or that a network with other labels holds one's name, which Podman
    won't create twice; or that ``pool`` has none left."""
    missing = _find_missing_networks(networks, runner_id, workspace_id)
    clash = _find_clash(networks, [name for name, _, _ in missing])
    return clash if clash is not None else _place_networks(pool, networks, missing)


def _place_networks(
    pool: IPv4Network,
    networks: Sequence[ListedNetwork],
    missing: Sequence[tuple[str, NetworkKind, dict[str, str]]],
) -> tuple[NetworkCreation, ...] | SubnetsExhausted:
    """The creations of the networks ``missing``, by name, kind and labels, each on the first
    /24 of ``pool`` that neither one of ``networks`` nor another created overlaps; or that
    ``pool`` has none left."""
    taken = [subnet for network in networks for subnet in _read_subnets(network)]
    subnets = _choose_subnets(pool, taken, len(missing))
    if len(subnets) < len(missing):
        return SubnetsExhausted(pool)
    return tuple(
        NetworkCreation(name, kind, labels, subnet)
        for (name, kind, labels), subnet in zip(missing, subnets, strict=True)
    )


def _find_clash(networks: Iterable[ListedNetwork], names: Sequence[str]) -> NetworkClash | None:
    """The clash of the first of ``names``, those of networks not found by name and labels,
    that one of ``networks`` holds anyway, under other labels; none when none is held."""
    held = {network.name for network in networks}
    return next((NetworkClash(name) for name in names if name in held), None)


def _find_missing_networks(
    networks: Sequence[ListedNetwork], runner_id: str, workspace_id: str
) -> tuple[tuple[str, NetworkKind, dict[str, str]], ...]:
    """The name, kind and labels of each of runner ``runner_id``'s egress network and the
    workspace ``workspace_id``'s run network that ``networks`` don't hold, found by name and
    labels, so a labelled network under another name, such as one from before the run network's
    name held its runner's id, isn't one every user derives the name of."""
    wanted = (
        (
            name_egress_network(runner_id),
            NetworkKind.EGRESS,
            label_network(NetworkKind.EGRESS, runner_id),
        ),
        (
            name_run_network(runner_id, workspace_id),
            NetworkKind.RUN,
            label_network(NetworkKind.RUN, runner_id, workspace_id),
        ),
    )
    return tuple(
        (name, kind, labels)
        for name, kind, labels in wanted
        if not _find_network(networks, name, labels)
    )


def _find_network(networks: Iterable[ListedNetwork], name: str, labels: Mapping[str, str]) -> bool:
    """Whether one of ``networks`` is named ``name`` and carries every one of ``labels``."""
    return any(
        network.name == name and labels.items() <= network.labels.items() for network in networks
    )


def _choose_subnets(
    pool: IPv4Network, taken: Sequence[IPv4Network], count: int
) -> tuple[IPv4Network, ...]:
    """The first ``count`` /24s of ``pool``, lowest first, that none of ``taken`` overlaps;
    fewer when fewer are free."""
    free = (
        subnet
        for subnet in pool.subnets(new_prefix=NETWORK_PREFIX_LENGTH)
        if not any(subnet.overlaps(other) for other in taken)
    )
    return tuple(itertools.islice(free, count))


def _read_subnets(network: ListedNetwork) -> tuple[IPv4Network, ...]:
    """``network``'s IPv4 subnets, passing over any that aren't."""
    parsed = (ipaddress.ip_network(subnet, strict=False) for subnet in network.subnets)
    return tuple(subnet for subnet in parsed if isinstance(subnet, IPv4Network))


def build_network_list_arguments() -> tuple[str, ...]:
    """The arguments after the Podman program that list every network, so a run network's
    subnet overlaps none of them."""
    return ("network", "ls", "--format", "json")


def build_network_create_arguments(creation: NetworkCreation) -> tuple[str, ...]:
    """The arguments after the Podman program that create the network ``creation`` asks for,
    a run network internal, with no route out."""
    return (
        "network",
        "create",
        *(
            argument
            for name, value in creation.labels.items()
            for argument in ("--label", f"{name}={value}")
        ),
        *_build_internal_arguments(creation.kind),
        "--subnet",
        str(creation.subnet),
        creation.name,
    )


def _build_internal_arguments(kind: NetworkKind) -> tuple[str, ...]:
    """The Podman arguments that make a network of ``kind`` internal: a run network's."""
    match kind:
        case NetworkKind.RUN:
            return ("--internal",)
        case NetworkKind.EGRESS:
            return ()
        case _:
            assert_never(kind)


def build_gateway_list_arguments(runner_id: str) -> tuple[str, ...]:
    """The arguments after the Podman program that list runner ``runner_id``'s gateway
    containers, stopped ones too."""
    return (
        "ps",
        "--all",
        "--format",
        "json",
        "--filter",
        f"label={RUNNER_LABEL}={runner_id}",
        "--filter",
        f"label={GATEWAY_LABEL}",
    )


def choose_gateway_step(
    gateways: Sequence[ListedGateway], request: GatewayTarget, runner_id: str
) -> GatewayStep:
    """What runner ``runner_id`` does, with ``gateways`` listed, to have its gateway ready for
    ``request``: nothing when one runs relaying to its upstream on its run network; connect it
    when it isn't on that network; else start one, having removed every one listed, on the
    egress network, the run networks they were on and the request's."""
    run_network = name_run_network(runner_id, request.workspace_id)
    if len(gateways) == 1 and _is_serving(gateways[0], request):
        gateway = gateways[0]
        if run_network in gateway.networks:
            return GatewayReady()
        return GatewayConnect(gateway.container_id)
    joined = sorted(_find_run_networks(gateways, runner_id) | {run_network})
    return GatewayStart(
        tuple(gateway.container_id for gateway in gateways),
        (name_egress_network(runner_id), *joined),
    )


def _find_run_networks(gateways: Iterable[ListedGateway], runner_id: str) -> set[str]:
    """Runner ``runner_id``'s run networks any of ``gateways`` is on: those named for it, not
    another runner's or one from before run networks' names held their runner's id."""
    prefix = _name_run_networks(runner_id)
    return {
        network
        for gateway in gateways
        for network in gateway.networks
        if network.startswith(prefix)
    }


def _is_serving(gateway: ListedGateway, request: GatewayTarget) -> bool:
    """Whether ``gateway`` runs, relaying to ``request``'s upstream."""
    return gateway.state == "running" and gateway.upstream == request.upstream


def build_gateway_run_arguments(
    request: GatewayTarget, image: str, runner_id: str, networks: Sequence[str]
) -> tuple[str, ...]:
    """The arguments after the Podman program that start runner ``runner_id``'s gateway from
    ``image`` on ``networks``, labelled as its and with the upstream it relays to, running
    ``orbit egress`` from every address on :data:`GATEWAY_PORT` to ``request``'s upstream, and
    its proxy from every address on :data:`PROXY_PORT`, reading :data:`ALLOW_FILE`, with no
    added capabilities."""
    return (
        "run",
        "--detach",
        "--init",
        "--name",
        name_gateway(runner_id),
        "--label",
        f"{RUNNER_LABEL}={runner_id}",
        "--label",
        f"{GATEWAY_LABEL}={request.upstream}",
        *(argument for network in networks for argument in ("--network", network)),
        "--entrypoint",
        "orbit",
        image,
        "egress",
        "--listen",
        f"0.0.0.0:{GATEWAY_PORT}",
        "--upstream",
        request.upstream,
        "--proxy-listen",
        f"0.0.0.0:{PROXY_PORT}",
        "--allow-file",
        ALLOW_FILE,
    )


def build_allow_write_arguments(runner_id: str) -> tuple[str, ...]:
    """The arguments after the Podman program that write their stdin to runner
    ``runner_id``'s gateway's :data:`ALLOW_FILE`, whole, through :data:`WRITE_ALLOW_FILE`."""
    return (
        "exec",
        "--interactive",
        name_gateway(runner_id),
        "sh",
        "-c",
        WRITE_ALLOW_FILE,
        "sh",
        ALLOW_FILE,
    )


def find_run_subnet(
    networks: Iterable[ListedNetwork],
    creations: Iterable[NetworkCreation],
    runner_id: str,
    workspace_id: str,
) -> IPv4Network | None:
    """The subnet of runner ``runner_id``'s run network for the workspace ``workspace_id``: the
    one it was created on, among ``creations``, or the first IPv4 one it's listed with, among
    ``networks``; none when it's in neither, or listed with none."""
    name = name_run_network(runner_id, workspace_id)
    created = (creation.subnet for creation in creations if creation.name == name)
    listed = (
        subnet for network in networks if network.name == name for subnet in _read_subnets(network)
    )
    return next(itertools.chain(created, listed), None)


def put_allowance(
    allowances: GatewayAllowances, report_token: str, network: NetworkEgress | None
) -> GatewayAllowances:
    """``allowances`` reporting with ``report_token``, and with ``network`` in place of any
    other for its workspace or on its subnet, when given."""
    kept = tuple(
        each
        for each in allowances.networks
        if network is None
        or (each.workspace_id != network.workspace_id and each.subnet != network.subnet)
    )
    added = () if network is None else (network,)
    return GatewayAllowances(report_token, (*kept, *added))


def find_allowed_subnet(allowances: GatewayAllowances, workspace_id: str) -> IPv4Network | None:
    """The subnet ``allowances`` hold for the workspace ``workspace_id``'s run network; none when
    they hold none for it, as before the runner first readied the gateway for it."""
    return next(
        (each.subnet for each in allowances.networks if each.workspace_id == workspace_id), None
    )


def allow_known_network(
    allowances: GatewayAllowances, request: GatewayTarget
) -> GatewayAllowances | None:
    """``allowances`` reporting with ``request``'s token and letting its workspace's run network
    reach its egress, on the subnet they already hold for that network; none when they hold
    none for it, so its subnet must be listed."""
    subnet = find_allowed_subnet(allowances, request.workspace_id)
    if subnet is None:
        return None
    network = NetworkEgress(subnet, request.workspace_id, request.egress)
    return put_allowance(allowances, request.report_token, network)


def drop_allowance(allowances: GatewayAllowances, workspace_id: str) -> GatewayAllowances:
    """``allowances`` without the workspace ``workspace_id``'s run network."""
    kept = tuple(each for each in allowances.networks if each.workspace_id != workspace_id)
    return GatewayAllowances(allowances.report_token, kept)


def build_address_arguments(container_id: str, network: str) -> tuple[str, ...]:
    """The arguments after the Podman program that print the address the container
    ``container_id`` has on ``network``."""
    template = f'{{{{(index .NetworkSettings.Networks "{network}").IPAddress}}}}'
    return ("inspect", "--format", template, container_id)


def read_address(output: str) -> str | None:
    """The address ``podman inspect`` printed as ``output``; none when it printed what isn't
    one, such as nothing."""
    printed = output.strip()
    try:
        return str(ipaddress.ip_address(printed))
    except ValueError:
        return None


def add_gateway_host(
    arguments: tuple[str, ...], runner_id: str, address: str | None
) -> tuple[str, ...]:
    """``arguments``, a ``podman build``'s after the Podman program, resolving runner
    ``runner_id``'s gateway's name to ``address``, its address on the build's run network, as
    that network's DNS doesn't answer a build's steps; as they are without one."""
    if address is None:
        return arguments
    command, *rest = arguments
    return (command, "--add-host", f"{name_gateway(runner_id)}:{address}", *rest)


def build_network_connect_arguments(network: str, container_id: str) -> tuple[str, ...]:
    """The arguments after the Podman program that connect the container ``container_id`` to
    ``network``."""
    return ("network", "connect", network, container_id)


@dataclass(frozen=True)
class NetworkUser:
    """A container on a run network, as ``podman ps`` lists it: its ``container_id`` and
    ``labels``."""

    container_id: str
    labels: Mapping[str, str]


@dataclass(frozen=True)
class NetworkDetach:
    """The run network may go once the runner's gateways ``container_ids`` are disconnected
    from it."""

    container_ids: tuple[str, ...]


@dataclass(frozen=True)
class NetworkInUse:
    """A container other than the runner's gateway is on the run network, so it stays."""


def build_network_users_arguments(network: str) -> tuple[str, ...]:
    """The arguments after the Podman program that list every container on ``network``,
    stopped ones too."""
    return ("ps", "--all", "--format", "json", "--filter", f"network={network}")


def choose_network_detach(
    users: Iterable[NetworkUser], runner_id: str
) -> NetworkDetach | NetworkInUse:
    """What runner ``runner_id`` does before removing a run network ``users`` are on: detach
    its gateways from it, when they're all there is; keep it, when anything else is, as a run
    container, another runner's gateway or a container made by hand."""
    listed = tuple(users)
    gateways = tuple(user.container_id for user in listed if _is_own_gateway(user, runner_id))
    return NetworkDetach(gateways) if len(gateways) == len(listed) else NetworkInUse()


def _is_own_gateway(user: NetworkUser, runner_id: str) -> bool:
    """Whether ``user`` is runner ``runner_id``'s gateway."""
    return user.labels.get(RUNNER_LABEL) == runner_id and GATEWAY_LABEL in user.labels


def build_network_disconnect_arguments(network: str, container_id: str) -> tuple[str, ...]:
    """The arguments after the Podman program that disconnect the container ``container_id``
    from ``network``."""
    return ("network", "disconnect", network, container_id)


def build_network_remove_arguments(network: str) -> tuple[str, ...]:
    """The arguments after the Podman program that remove ``network``, unless a container is on
    it."""
    return ("network", "rm", network)


NETWORK_NOT_FOUND = 1
"""The status ``podman network rm`` exits with when the network is gone."""

NETWORK_NOT_FOUND_MESSAGE = "network not found"
"""What ``podman network rm`` says of a network that's gone."""

NETWORK_IN_USE = 2
"""The status ``podman network rm`` exits with when a container is on the network."""


class NetworkRemoval(Enum):
    """What ``podman network rm`` did with a run network."""

    REMOVED = "removed"
    """The network is gone: removed, or gone already."""

    IN_USE = "in use"
    """The network is left in place, as one a container is on."""

    FAILED = "failed"
    """Podman failed otherwise."""


def read_network_removal(status: int, errors: str) -> NetworkRemoval:
    """What ``podman network rm`` of a run network did, having exited with ``status`` and said
    ``errors``: a network gone already counts as removed."""
    if status == 0:
        return NetworkRemoval.REMOVED
    if status == NETWORK_IN_USE:
        return NetworkRemoval.IN_USE
    if status == NETWORK_NOT_FOUND and NETWORK_NOT_FOUND_MESSAGE in errors:
        return NetworkRemoval.REMOVED
    return NetworkRemoval.FAILED
