from collections.abc import Sequence
from datetime import timedelta

from orbit.agent.domain.egress import MCP_LOOPBACK, MCP_PATH, build_http_url, parse_upstream
from orbit.agent.domain.runner_rules import (
    RECORD_LINES,
    TOOLS_DIRECTORY,
    StatsUnreadable,
    parse_process_stats,
)
from orbit.agent.domain.runtimes import word_missing_program
from orbit.agent.domain.stray_processes import ProcessIdentity

BUSYBOX = f"{TOOLS_DIRECTORY}/busybox"

MISSING_BUSYBOX = word_missing_program("busybox", "busybox")

PROBE_ATTEMPTS = 50

PROBE_INTERVAL = timedelta(milliseconds=100)

FORWARDER_CONNECTIONS = 64

REPORT_LINES = RECORD_LINES

REPORT_OWN_PROCESS = (
    'read -r stat 2>/dev/null < /proc/$$/stat && printf "%s\\n%s\\n\\n" "$$" "$stat";'
    ' exec "$@" > /dev/null'
)


def build_kiro_mcp_url(port: int) -> str:
    return build_http_url(MCP_LOOPBACK, port, MCP_PATH)


def build_forwarder_command(busybox: Sequence[str], gateway_url: str, port: int) -> tuple[str, ...]:
    """The forwarder listening on the container's loopback at ``port``, in the foreground, with
    no idle timeout, running busybox's ``nc`` to the gateway at ``gateway_url`` per connection.
    Raises :class:`ValueError` when ``gateway_url`` isn't ``http://HOST:PORT/PATH``."""
    gateway = parse_upstream(gateway_url)
    return (
        *busybox,
        "tcpsvd",
        "-c",
        str(FORWARDER_CONNECTIONS),
        MCP_LOOPBACK,
        str(port),
        *busybox,
        "nc",
        gateway.host,
        str(gateway.port),
    )


def build_reporting_command(busybox: Sequence[str], command: Sequence[str]) -> tuple[str, ...]:
    """``command`` run by busybox's ``sh`` that first prints its own process's record, as
    :data:`LIST_PROCESSES` prints one, then becomes ``command``, its output thrown away, so the
    record names ``command``'s process as the container sees it."""
    return (*busybox, "sh", "-c", REPORT_OWN_PROCESS, "forwarder", *command)


def read_own_process(report: str) -> ProcessIdentity | None:
    """The process :func:`build_reporting_command`'s ``report`` names, or ``None`` when it isn't
    exactly one process's record."""
    processes = parse_process_stats(report)
    if isinstance(processes, StatsUnreadable) or len(processes) != 1:
        return None
    [process] = processes
    return process


def build_forwarder_probe(busybox: Sequence[str], port: int) -> tuple[str, ...]:
    return (*busybox, "nc", "-z", MCP_LOOPBACK, str(port))


def word_forwarder_exit(url: str, stderr: str) -> str:
    said = f": {stderr}" if stderr else ""
    return (
        f"The forwarder giving Kiro orbit's tools at {url} exited before it accepted"
        f" a connection{said}"
    )


def word_forwarder_silence(url: str, waited: timedelta) -> str:
    return (
        f"The forwarder giving Kiro orbit's tools at {url} accepted no connection"
        f" within {waited.total_seconds():g} seconds"
    )
