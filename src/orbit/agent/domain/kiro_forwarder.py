from collections.abc import Sequence

from orbit.agent.domain.egress import MCP_LOOPBACK, MCP_PATH, build_http_url, parse_upstream
from orbit.agent.domain.runner_rules import TOOLS_DIRECTORY

BUSYBOX = f"{TOOLS_DIRECTORY}/busybox"

FORWARDER_CONNECTIONS = 64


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


def build_forwarder_probe(busybox: Sequence[str], port: int) -> tuple[str, ...]:
    return (*busybox, "nc", "-z", MCP_LOOPBACK, str(port))
