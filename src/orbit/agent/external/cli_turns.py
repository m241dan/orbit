"""What orbit's runners of agent CLIs share: the CLI session each agent's turns resume, starting
a turn's CLI, and following what it prints until it exits, a CLI exiting without finishing the
turn having crashed. How each CLI's output reads is its own runner's."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

from orbit.agent.application.ports import ContainerPlace, RunningProcess, Spawner, SpawnOptions
from orbit.agent.external.processes import start_failure
from orbit.protocol import Event, TurnFinished

# Tool results (e.g. whole files) arrive as single JSON lines; allow large ones.
LINE_LIMIT = 64 * 1024 * 1024
# How much of the end of a CLI's stderr is kept, to report a crash.
STDERR_TAIL = 64 * 1024
# The variables that send headers with OTLP, which may hold the key to orbit's collector; an
# agent, which can run any command, could leak it.
OTLP_HEADER_VARIABLES = (
    "OTEL_EXPORTER_OTLP_HEADERS",
    "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
    "OTEL_EXPORTER_OTLP_METRICS_HEADERS",
    "OTEL_EXPORTER_OTLP_LOGS_HEADERS",
)


UNHOUSED = "This agent has no container to run in; orbit runs agents only in habitats."
"""Why a turn's CLI no container houses doesn't start."""


def _read_utc_clock() -> datetime:
    """The time now, in UTC."""
    return datetime.now(UTC)


@dataclass(frozen=True)
class RunnerWiring:
    """What every runner's :meth:`build` is given, each taking what it needs: the ``spawner``
    its agents' processes start through, the OTLP collector at ``endpoint`` its agents send their
    telemetry to over ``protocol``, if given, and the ``clock`` start-up recovery reads."""

    spawner: Spawner
    endpoint: str | None = None
    protocol: str = "http/protobuf"
    clock: Callable[[], datetime] = _read_utc_clock


class Conversations:
    """The CLI session each agent's turns resume, by the agent's id."""

    def __init__(self) -> None:
        self._conversations: dict[str, str] = {}  # Agent id -> its CLI session's id.

    def conversation(self, agent_id: str) -> str | None:
        """The id of the CLI session agent ``agent_id``'s turns resume."""
        return self._conversations.get(agent_id)

    def set_conversation(self, agent_id: str, handle: str | None) -> None:
        """Have agent ``agent_id``'s next turn resume the CLI session ``handle``, or start a new
        one when it's ``None``."""
        if handle is None:
            self._conversations.pop(agent_id, None)
        else:
            self._conversations[agent_id] = handle

    def remember(self, agent_id: str, session_id: str | None) -> None:
        """Note the CLI session ``session_id`` a turn ran in as agent ``agent_id``'s, if the turn
        reported one."""
        if session_id:
            self._conversations[agent_id] = session_id


class StderrTail:
    """The last ``limit`` bytes of what a CLI writes to its stderr, kept as it's drained."""

    def __init__(self, limit: int = STDERR_TAIL) -> None:
        self._limit = limit
        self._tail = b""

    async def drain(self, stderr: asyncio.StreamReader | None) -> None:
        """Read ``stderr`` until it ends, keeping only its tail, so the CLI never blocks writing
        to it; nothing when it isn't piped."""
        if stderr is None:
            return
        while chunk := await stderr.read(self._limit):
            self._tail = (self._tail + chunk)[-self._limit :]

    def read(self) -> str:
        """The tail kept so far, decoded with replacements and stripped; empty when there's
        none."""
        return self._tail.decode(errors="replace").strip()


@dataclass(frozen=True)
class CliCommand:
    """How a turn's CLI runs: as ``args``, with the environment ``env``, in ``cwd``, in the
    container ``place``, none for a launch no container houses, which never starts.
    ``missing_hint`` follows the message saying the program is missing.
    ``process_tag`` is the tag the CLI and every process it starts carry."""

    args: tuple[str, ...]
    env: Mapping[str, str]
    cwd: str
    missing_hint: str
    process_tag: str = field(kw_only=True)
    place: ContainerPlace | None = None


async def started(
    stack: contextlib.AsyncExitStack, spawner: Spawner, command: CliCommand, stdin: int
) -> RunningProcess:
    """``command``'s CLI, started by ``spawner`` in its place, running with ``stdin`` (such as
    ``asyncio.subprocess.PIPE``) as its stdin and its stdout and stderr piped, stopped with
    whatever it started when ``stack`` closes.

    Raises RuntimeError saying why when it can't start, as when no container houses it.
    """
    if command.place is None:
        raise RuntimeError(UNHOUSED)
    try:
        return await stack.enter_async_context(
            spawner.spawn(
                command.args,
                command.place,
                SpawnOptions(
                    cwd=command.cwd,
                    env=command.env,
                    process_tag=command.process_tag,
                    stdin=stdin,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    limit=LINE_LIMIT,
                ),
            )
        )
    except OSError as error:
        hint = command.missing_hint
        raise RuntimeError(
            start_failure(command.args, command.cwd, error, missing_hint=hint)
        ) from None


async def followed(
    process: RunningProcess,
    events: Callable[[asyncio.StreamReader], AsyncIterator[Event]],
    crash: Callable[[int, str], Exception],
) -> AsyncIterator[Event]:
    """The events ``events`` reads from the CLI ``process``'s stdout, until it exits; it was
    started with its stdout and stderr piped. Its stderr is drained meanwhile, keeping its last
    :data:`STDERR_TAIL` bytes, and no longer once this ends, however it ends.

    Raises ``crash`` of its exit status and its stderr's tail if it exits without an event
    finishing the turn.
    """
    stdout, stderr_pipe = _pipes(process)
    tail = StderrTail()
    stderr = asyncio.create_task(tail.drain(stderr_pipe))
    try:
        finished = False
        async for event in events(stdout):
            finished = finished or isinstance(event, TurnFinished)
            yield event
        # Let the CLI exit on its own once it's done, so it can save its session.
        status = await process.wait()
        if not finished:
            await stderr
            raise crash(status, tail.read())
    finally:
        stderr.cancel()


def _pipes(
    process: RunningProcess,
) -> tuple[asyncio.StreamReader, asyncio.StreamReader]:
    """The process's stdout and stderr; it was started with both piped."""
    assert process.stdout and process.stderr
    return process.stdout, process.stderr


class Crashed(RuntimeError):
    """The CLI ran but exited without finishing the turn."""


def crashed(program: str, status: int, stderr: str) -> Crashed:
    """The error for the CLI ``program`` exiting with ``status`` and ``stderr`` without finishing
    the turn: its stderr, or its status when it printed none."""
    return Crashed(stderr or f"{program} exited with status {status}")
