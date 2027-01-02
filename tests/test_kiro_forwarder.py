from datetime import timedelta

import pytest

from orbit.agent.domain.kiro_forwarder import (
    BUSYBOX,
    MISSING_BUSYBOX,
    PROBE_ATTEMPTS,
    PROBE_INTERVAL,
    REPORT_OWN_PROCESS,
    build_forwarder_command,
    build_forwarder_probe,
    build_kiro_mcp_url,
    build_reporting_command,
    read_own_process,
    word_forwarder_exit,
    word_forwarder_silence,
)
from orbit.agent.domain.mcp_servers import refuse_kiro_mcp_url
from orbit.agent.domain.runner_networks import GATEWAY_PORT, KIRO_MCP_PORT, build_gateway_url
from orbit.agent.domain.stray_processes import ProcessIdentity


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


def test_the_reporting_command_runs_the_forwarder_under_busyboxs_sh() -> None:
    forwarder = ("bb", "tcpsvd", "127.0.0.1", "5000")

    assert build_reporting_command(("bb",), forwarder) == (
        "bb",
        "sh",
        "-c",
        REPORT_OWN_PROCESS,
        "forwarder",
        *forwarder,
    )


STAT = "7 (sh) S 1 7 7 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 900 1000 200"


def test_a_report_of_one_process_names_it() -> None:
    assert read_own_process(f"7\n{STAT}\n\n") == ProcessIdentity(7, 900)


@pytest.mark.parametrize(
    "report",
    [
        "",
        "7\n",
        f"8\n{STAT}\n\n",
        "not\na\nreport\n",
        f"7\n{STAT}\n\n9\n{STAT.replace('7', '9')}\n\n",
    ],
    ids=["nothing", "cut short", "another pid", "garbled", "two processes"],
)
def test_a_report_that_isnt_one_processs_record_names_none(report: str) -> None:
    assert read_own_process(report) is None


def test_a_missing_busybox_is_named_once_beside_the_tools_image_setting() -> None:
    assert MISSING_BUSYBOX == "Is busybox in the habitat's tools image ([habitats] tools_image)?"


def test_a_forwarder_that_exits_is_worded_with_its_stderr() -> None:
    assert word_forwarder_exit("http://127.0.0.1:47801/mcp", "tcpsvd: bind: Address in use") == (
        "The forwarder giving Kiro orbit's tools at http://127.0.0.1:47801/mcp exited before it"
        " accepted a connection: tcpsvd: bind: Address in use"
    )


def test_a_forwarder_that_exits_silently_is_worded_without_stderr() -> None:
    assert word_forwarder_exit("http://127.0.0.1:47801/mcp", "") == (
        "The forwarder giving Kiro orbit's tools at http://127.0.0.1:47801/mcp exited before it"
        " accepted a connection"
    )


def test_a_forwarder_that_accepts_nothing_is_worded_with_the_wait() -> None:
    assert word_forwarder_silence("http://127.0.0.1:47801/mcp", timedelta(seconds=0.3)) == (
        "The forwarder giving Kiro orbit's tools at http://127.0.0.1:47801/mcp accepted no"
        " connection within 0.3 seconds"
    )


def test_the_forwarder_is_probed_for_five_seconds() -> None:
    assert timedelta(seconds=5) == PROBE_INTERVAL * PROBE_ATTEMPTS
