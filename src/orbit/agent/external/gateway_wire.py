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
from orbit.agent.domain.hosts import is_host_name

MAX_REPORT_BYTES = 4096

WireEgress = Literal["open"] | tuple[str, ...]


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class WireAllowance(_Closed):
    subnet: str
    workspace_id: str
    allowed: WireEgress
    mirrors: tuple[str, ...] = ()


class WireAllowances(_Closed):
    report_token: str
    networks: tuple[WireAllowance, ...]


class RefusalReport(_Closed):
    client_address: str
    host: str


def encode_egress(egress: Egress) -> WireEgress:
    if isinstance(egress, EgressOpen):
        return "open"
    return tuple(sorted(egress.hosts))


def encode_mirrors(egress: Egress) -> tuple[str, ...]:
    return () if isinstance(egress, EgressOpen) else tuple(sorted(egress.mirrors))


def decode_egress(allowed: WireEgress, mirrors: tuple[str, ...] = ()) -> Egress:
    """What ``allowed`` lets runs reach, with ``mirrors`` among its hosts at a private address
    too. Raises ``ValueError`` naming a listed host or mirror that isn't a host name."""
    if allowed == "open":
        return EgressOpen()
    egress = list_egress(allowed, mirrors)
    for host in sorted(egress.hosts | egress.mirrors):
        if not is_host_name(host):
            raise ValueError(f"{host!r} isn't a host name")
    return egress


def encode_allowances(allowances: GatewayAllowances) -> bytes:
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
    """The allowances the file the runner wrote, ``text``, holds. Raises ``ValueError`` when it
    holds none."""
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
    """The refusal report ``body`` holds. Raises ``ValueError`` when it holds none, or is longer
    than :data:`MAX_REPORT_BYTES` bytes."""
    if len(body) > MAX_REPORT_BYTES:
        raise ValueError(f"a refusal report is longer than {MAX_REPORT_BYTES} bytes")
    try:
        return RefusalReport.model_validate_json(body)
    except ValidationError as error:
        raise ValueError(f"the report isn't one: {error.error_count()} problems") from None
