"""What a host, an address and a port may be, judged alike by the user config, the gateway's
rules and the runner's checks."""

from ipaddress import ip_address

import pytest

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.egress import is_mcp_loopback, parse_listen, parse_upstream
from orbit.agent.domain.habitat_settings import HabitatSettings, check_host_names, load_habitats
from orbit.agent.domain.hosts import (
    is_host_name,
    is_host_name_or_ipv4,
    is_host_or_address,
    is_port,
    parse_address,
    parse_written_address,
    unwrap_ipv4_mapped,
)
from orbit.agent.domain.runner_checks import RunnerAccepted
from orbit.agent.domain.runner_networks import GatewayTarget, check_gateway
from orbit.agent.external.gateway_wire import WireEgress, decode_egress

HOSTS = [
    ("orbit.lan", True),
    ("orbit-.lan", False),
    ("-orbit", False),
    ("a..b", False),
    ("10.0.0.1", True),
    ("::1", True),
    ("", False),
]

HOST_NAMES = [host for host, _ in HOSTS if parse_address(host) is None]
"""The entries of :data:`HOSTS` that aren't IP addresses."""


def is_config_upstream_host(host: str) -> bool:
    """Whether the user config takes ``host`` as ``[habitats] mcp_upstream_host``."""
    try:
        load_habitats({"habitats": {"mcp_upstream_host": host}})
    except ConfigError:
        return False
    return True


def is_runner_upstream_host(host: str) -> bool:
    """Whether the runner takes ``host`` as a gateway's upstream host."""
    return check_gateway(GatewayTarget(host, 18779, "w1"), "img", "r1") == RunnerAccepted()


def is_config_host_name(host: str, key: str) -> bool:
    """Whether the user config takes ``host`` in its ``[habitats]`` list ``key``."""
    try:
        load_habitats({"habitats": {key: [host]}})
    except ConfigError:
        return False
    return True


def is_checked_host_name(host: str) -> bool:
    """Whether :func:`check_host_names`, which checks a project's ``allowed_hosts`` too, takes
    ``host``."""
    try:
        check_host_names((host,))
    except ValueError:
        return False
    return True


def is_wire_host_name(allowed: WireEgress, mirrors: tuple[str, ...]) -> bool:
    """Whether the gateway's wire takes ``allowed`` with ``mirrors``."""
    try:
        decode_egress(allowed, mirrors)
    except ValueError:
        return False
    return True


def test_the_host_names_cover_good_and_bad_names() -> None:
    assert {"orbit.lan", "orbit-.lan", "-orbit", "a..b"} <= set(HOST_NAMES)
    assert is_host_name("orbit.lan")
    assert not any(is_host_name(host) for host in ("orbit-.lan", "-orbit", "a..b"))


@pytest.mark.parametrize("host", HOST_NAMES)
def test_the_config_lists_judge_a_host_name_as_the_shared_rule_does(host: str) -> None:
    verdict = is_host_name(host)
    assert is_checked_host_name(host) is verdict
    assert is_config_host_name(host, "public_registries") is verdict
    assert is_config_host_name(host, "mirror_hosts") is verdict
    assert is_config_host_name(host, "fetch_blocked") is verdict


@pytest.mark.parametrize("host", HOST_NAMES)
def test_the_gateway_wire_judges_a_host_name_as_the_shared_rule_does(host: str) -> None:
    verdict = is_host_name(host)
    assert is_wire_host_name((host,), ()) is verdict
    assert is_wire_host_name(("orbit.lan",), (host,)) is verdict


@pytest.mark.parametrize(("host", "verdict"), HOSTS)
def test_the_config_and_the_runner_judge_an_upstream_host_alike(host: str, verdict: bool) -> None:
    assert (is_config_upstream_host(host), is_runner_upstream_host(host)) == (verdict, verdict)


@pytest.mark.parametrize(("host", "verdict"), HOSTS)
def test_a_host_name_or_address_is_told_from_anything_else(host: str, verdict: bool) -> None:
    assert is_host_or_address(host) is verdict


@pytest.mark.parametrize(
    ("address", "unwrapped"),
    [
        ("::ffff:127.0.0.1", "127.0.0.1"),
        ("::ffff:10.0.0.1", "10.0.0.1"),
        ("::1", "::1"),
        ("10.0.0.1", "10.0.0.1"),
    ],
)
def test_an_ipv4_mapped_address_unwraps_to_the_ipv4_one_it_carries(
    address: str, unwrapped: str
) -> None:
    assert unwrap_ipv4_mapped(ip_address(address)) == ip_address(unwrapped)


@pytest.mark.parametrize(
    ("text", "address"),
    [
        ("10.0.0.1", "10.0.0.1"),
        ("::1", "::1"),
        ("::ffff:127.0.0.1", "127.0.0.1"),
    ],
)
def test_an_address_parses_to_itself_unwrapped_if_ipv4_mapped(text: str, address: str) -> None:
    assert parse_address(text) == ip_address(address)


@pytest.mark.parametrize("text", ["orbit.lan", "", "10.0.0.256"])
def test_anything_but_an_address_parses_to_none(text: str) -> None:
    assert parse_address(text) is None
    assert parse_written_address(text) is None


@pytest.mark.parametrize("text", ["10.0.0.1", "::1", "::ffff:127.0.0.1"])
def test_a_written_address_parses_to_itself_even_if_ipv4_mapped(text: str) -> None:
    assert parse_written_address(text) == ip_address(text)


@pytest.mark.parametrize(
    ("host", "verdict"),
    [
        ("orbit.lan", True),
        ("93.184.216.34", True),
        ("::1", False),
        ("::ffff:93.184.216.34", False),
        ("bad_host!", False),
        ("", False),
    ],
)
def test_only_host_names_and_ipv4_addresses_are_host_names_or_ipv4(
    host: str, verdict: bool
) -> None:
    assert is_host_name_or_ipv4(host) is verdict


@pytest.mark.parametrize(
    ("address", "loopback"),
    [("::ffff:127.0.0.1", True), ("::ffff:127.0.0.2", False), ("::1", True)],
)
def test_the_listen_address_and_the_loopback_check_unwrap_mapped_addresses_alike(
    address: str, loopback: bool
) -> None:
    canonical = HabitatSettings(mcp_listen=address).mcp_listen
    assert canonical == str(unwrap_ipv4_mapped(ip_address(address)))
    assert is_mcp_loopback(address) is loopback
    assert is_mcp_loopback(str(canonical)) is loopback


@pytest.mark.parametrize(
    ("port", "lowest", "verdict"),
    [(0, 0, True), (0, 1, False), (1, 1, True), (65535, 1, True), (65536, 0, False)],
)
def test_a_port_is_from_the_lowest_to_65535(port: int, lowest: int, verdict: bool) -> None:
    assert is_port(port, lowest) is verdict


@pytest.mark.parametrize(("port", "accepted"), [("0", True), ("65535", True), ("65536", False)])
def test_a_listen_address_takes_ports_from_0(port: str, accepted: bool) -> None:
    if accepted:
        assert parse_listen(f"gateway:{port}").port == int(port)
    else:
        with pytest.raises(ValueError, match="no port from 0 to 65535"):
            parse_listen(f"gateway:{port}")


@pytest.mark.parametrize(
    ("port", "accepted"),
    [("0", False), ("1", True), ("65535", True), ("65536", False), ("x", False)],
)
def test_an_upstream_takes_ports_from_1(port: str, accepted: bool) -> None:
    url = f"http://orbit:{port}/mcp"
    if accepted:
        assert parse_upstream(url).port == int(port)
    else:
        with pytest.raises(ValueError, match="no port from 1 to 65535"):
            parse_upstream(url)


@pytest.mark.parametrize(
    ("port", "accepted"), [(0, False), (1, True), (65535, True), (65536, False)]
)
def test_the_runner_takes_upstream_ports_from_1(port: int, accepted: bool) -> None:
    check = check_gateway(GatewayTarget("orbit", port, "w1"), "img", "r1")
    assert (check == RunnerAccepted()) is accepted
