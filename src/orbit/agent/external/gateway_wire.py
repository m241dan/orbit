"""The gateway's wire, which the runner, the gateway and ``orbit serve`` share: what a run
network's runs may reach as a ``gateway`` request carries it, the file the runner writes into
the gateway saying what its proxy allows each run network, and the report of a refused host the
gateway sends ``orbit serve``. Every model is closed, so a field it doesn't know makes it a
refusal."""

from ipaddress import IPv4Network
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from orbit.agent.domain.egress import (
    Egress,
    EgressOpen,
    GatewayAllowances,
    NetworkEgress,
    list_egress,
)
from orbit.agent.domain.habitat_settings import is_host_name

MAX_REPORT = 4096
"""The most bytes a refusal report's body may hold; a longer one is refused."""

WireEgress = Literal["open"] | tuple[str, ...]
"""What a run network's runs may reach: any host, ``"open"``, or the host names listed."""


class _Closed(BaseModel):
    """A wire model refusing fields it doesn't know and coercing nothing."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class WireAllowance(_Closed):
    """The runs on the workspace ``workspace_id``'s run network, ``subnet``, may reach
    ``allowed``, the ``mirrors`` among them at a private address too."""

    subnet: str
    workspace_id: str
    allowed: WireEgress
    mirrors: tuple[str, ...] = ()


class WireAllowances(_Closed):
    """What the gateway's proxy allows each run network, ``networks``, and the token it reports
    refusals with, ``report_token``."""

    report_token: str
    networks: tuple[WireAllowance, ...]


class RefusalReport(_Closed):
    """The gateway's proxy refused ``host`` to the run at ``client_address``."""

    client_address: str
    host: str


def encode_egress(egress: Egress) -> WireEgress:
    """``egress`` as the wire carries it, a list's hosts sorted."""
    if isinstance(egress, EgressOpen):
        return "open"
    return tuple(sorted(egress.hosts))


def encode_mirrors(egress: Egress) -> tuple[str, ...]:
    """The mirrors ``egress`` lists, as the wire carries them, sorted; none when it's open."""
    return () if isinstance(egress, EgressOpen) else tuple(sorted(egress.mirrors))


def decode_egress(allowed: WireEgress, mirrors: tuple[str, ...] = ()) -> Egress:
    """What ``allowed``, as the wire carries it, lets runs reach, with ``mirrors`` among its
    hosts at a private address too; an open one ignores them.

    Raises ``ValueError`` naming a listed host or mirror that, folded as hosts are compared,
    isn't a host name.
    """
    if allowed == "open":
        return EgressOpen()
    egress = list_egress(allowed, mirrors)
    for host in sorted(egress.hosts | egress.mirrors):
        if not is_host_name(host):
            raise ValueError(f"{host!r} isn't a host name")
    return egress


def encode_allowances(allowances: GatewayAllowances) -> bytes:
    """``allowances`` as the file the runner writes into the gateway."""
    wired = WireAllowances(
        report_token=allowances.report_token,
        networks=tuple(
            WireAllowance(
                subnet=str(network.subnet),
                workspace_id=network.workspace_id,
                allowed=encode_egress(network.egress),
                mirrors=encode_mirrors(network.egress),
            )
            for network in allowances.networks
        ),
    )
    return wired.model_dump_json().encode()


def parse_allowances(text: bytes) -> GatewayAllowances:
    """The allowances the file the runner wrote, ``text``, holds.

    Raises ``ValueError`` when it holds none, a subnet that isn't an IPv4 network among them.
    """
    try:
        wired = WireAllowances.model_validate_json(text)
    except ValidationError as error:
        raise ValueError(f"the allow file isn't one: {error.error_count()} problems") from None
    return GatewayAllowances(
        wired.report_token,
        tuple(
            NetworkEgress(
                IPv4Network(each.subnet),
                each.workspace_id,
                decode_egress(each.allowed, each.mirrors),
            )
            for each in wired.networks
        ),
    )


def parse_report(body: bytes) -> RefusalReport:
    """The refusal report ``body`` holds.

    Raises ``ValueError`` when it holds none, or is longer than :data:`MAX_REPORT` bytes.
    """
    if len(body) > MAX_REPORT:
        raise ValueError(f"a refusal report is longer than {MAX_REPORT} bytes")
    try:
        return RefusalReport.model_validate_json(body)
    except ValidationError as error:
        raise ValueError(f"the report isn't one: {error.error_count()} problems") from None
