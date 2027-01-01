import asyncio
import contextlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from orbit.agent.application.ports import AgentLaunch, RunningProcess, Spawner, SpawnOptions
from orbit.agent.domain.inherited_env import build_agent_env
from orbit.agent.domain.kiro_forwarder import (
    BUSYBOX,
    build_forwarder_command,
    build_forwarder_probe,
    build_kiro_mcp_url,
)
from orbit.agent.domain.runner_networks import KIRO_MCP_PORT
from orbit.agent.external.cli_turns import StderrTail
from orbit.agent.external.processes import start_failure
from orbit.execution.cancelling import stop
from orbit.execution.sleeping import sleep_for

PROBE_ATTEMPTS = 50
PROBE_INTERVAL = timedelta(milliseconds=100)
STDERR_WAIT = timedelta(seconds=1)
MISSING_HINT = "Is busybox (busybox) in the habitat's tools image ([habitats] tools_image)?"


class ForwarderFailed(RuntimeError):
    """Raised when the forwarder giving a Kiro turn orbit's tools on its container's loopback
    can't start, exits, or doesn't accept a connection in time."""


@dataclass(frozen=True)
class KiroForwarding:
    busybox: tuple[str, ...]
    port: int

    @property
    def url(self) -> str:
        return build_kiro_mcp_url(self.port)


CONTAINED_FORWARDING = KiroForwarding((BUSYBOX,), KIRO_MCP_PORT)


async def start_forwarder(
    stack: contextlib.AsyncExitStack,
    spawner: Spawner,
    forwarding: KiroForwarding,
    launch: AgentLaunch,
) -> None:
    """Start the forwarder from ``forwarding``'s port to the gateway at ``launch``'s url in
    ``launch``'s container, stopped when ``stack`` closes, and return once it accepts a connection.
    Raises :class:`ForwarderFailed` saying why when it can't start, exits first, or accepts none
    within :data:`PROBE_ATTEMPTS` probes."""
    command = build_forwarder_command(forwarding.busybox, launch.url, forwarding.port)
    process = await _start(stack, spawner, command, launch)
    tail = StderrTail()
    draining = asyncio.create_task(tail.drain(process.stderr))
    stack.push_async_callback(stop, draining)
    probe = build_forwarder_probe(forwarding.busybox, forwarding.port)
    for _ in range(PROBE_ATTEMPTS):
        if process.returncode is not None:
            await asyncio.wait({draining}, timeout=STDERR_WAIT.total_seconds())
            raise ForwarderFailed(_word_exit(forwarding, tail.read()))
        if await _is_accepting(spawner, probe, launch):
            return
        await sleep_for(PROBE_INTERVAL)
    raise ForwarderFailed(_word_silence(forwarding))


async def _start(
    stack: contextlib.AsyncExitStack, spawner: Spawner, command: Sequence[str], launch: AgentLaunch
) -> RunningProcess:
    options = _build_options(launch, asyncio.subprocess.DEVNULL)
    try:
        return await stack.enter_async_context(spawner.spawn(command, launch.place, options))
    except OSError as error:
        failure = start_failure(command, launch.cwd, error, missing_hint=MISSING_HINT)
        raise ForwarderFailed(failure) from None


async def _is_accepting(spawner: Spawner, probe: Sequence[str], launch: AgentLaunch) -> bool:
    options = _build_options(launch, asyncio.subprocess.PIPE)
    try:
        async with spawner.spawn(probe, launch.place, options) as process:
            await process.communicate()
            return await process.wait() == 0
    except OSError as error:
        failure = start_failure(probe, launch.cwd, error, missing_hint=MISSING_HINT)
        raise ForwarderFailed(failure) from None


def _build_options(launch: AgentLaunch, stdout: int) -> SpawnOptions:
    return SpawnOptions(
        cwd=launch.cwd,
        env=build_agent_env({}),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=stdout,
        stderr=asyncio.subprocess.PIPE,
    )


def _word_exit(forwarding: KiroForwarding, stderr: str) -> str:
    said = f": {stderr}" if stderr else ""
    return (
        f"The forwarder giving Kiro orbit's tools at {forwarding.url} exited before it accepted"
        f" a connection{said}"
    )


def _word_silence(forwarding: KiroForwarding) -> str:
    waited = (PROBE_INTERVAL * PROBE_ATTEMPTS).total_seconds()
    return (
        f"The forwarder giving Kiro orbit's tools at {forwarding.url} accepted no connection"
        f" within {waited:g} seconds"
    )
