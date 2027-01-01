import pytest

from orbit.agent.domain.kiro_forwarder import (
    BUSYBOX,
    build_forwarder_command,
    build_forwarder_probe,
    build_kiro_mcp_url,
)
from orbit.agent.domain.mcp_servers import refuse_kiro_mcp_url
from orbit.agent.domain.runner_networks import GATEWAY_PORT, KIRO_MCP_PORT, build_gateway_url


def test_kiros_tools_are_on_the_containers_loopback_at_the_kiro_port() -> None:
    assert build_kiro_mcp_url(KIRO_MCP_PORT) == "http://127.0.0.1:47801/mcp"
    assert refuse_kiro_mcp_url(build_kiro_mcp_url(KIRO_MCP_PORT)) is None


def test_the_kiro_port_is_unprivileged_and_not_the_gateways() -> None:
    assert 1024 < KIRO_MCP_PORT != GATEWAY_PORT


def test_the_forwarder_runs_tcpsvd_on_the_loopback_with_nc_to_the_gateway_per_connection() -> None:
    assert build_forwarder_command((BUSYBOX,), build_gateway_url("r1"), 47801) == (
        "/opt/orbit-tools/bin/busybox",
        "tcpsvd",
        "-c",
        "64",
        "127.0.0.1",
        "47801",
        "/opt/orbit-tools/bin/busybox",
        "nc",
        "orbit-gateway-r1",
        "8080",
    )


def test_the_forwarder_reaches_a_gateway_at_an_ipv6_address_by_its_bare_address() -> None:
    command = build_forwarder_command(("bb",), "http://[fd00::2]:9000/mcp", 5000)
    assert command[-3:] == ("nc", "fd00::2", "9000")
    assert command[4:6] == ("127.0.0.1", "5000")


def test_a_gateway_url_without_a_port_is_refused() -> None:
    with pytest.raises(ValueError, match="no port"):
        build_forwarder_command((BUSYBOX,), "http://orbit-gateway-r1/mcp", KIRO_MCP_PORT)


def test_the_probe_only_connects_to_the_forwarders_port() -> None:
    assert build_forwarder_probe((BUSYBOX,), 47801) == (
        "/opt/orbit-tools/bin/busybox",
        "nc",
        "-z",
        "127.0.0.1",
        "47801",
    )
