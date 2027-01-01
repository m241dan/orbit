import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import assert_never

from orbit.agent.application.ports import (
    ContainerPlace,
    IncompleteUsageNote,
    KilledForMemory,
    RunningProcess,
    Spawner,
    SpawnOptions,
)
from orbit.agent.domain.cgroup_memory import ProcessEnding
from orbit.agent.external.processes import start_failure
from orbit.execution.cancelling import stop
from orbit.protocol import Event, TurnEndReason, TurnFinished, Usage
from orbit.tracing import Telemetry

MAX_TURN_LINE_BYTES = 64 * 1024 * 1024
STDERR_TAIL = 64 * 1024
SECRET_OTLP_HEADER_VARIABLES = (
    "OTEL_EXPORTER_OTLP_HEADERS",
    "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
    "OTEL_EXPORTER_OTLP_METRICS_HEADERS",
    "OTEL_EXPORTER_OTLP_LOGS_HEADERS",
)


def _read_utc_clock() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class RunnerWiring:
    spawner: Spawner
    telemetry: Telemetry
    endpoint: str | None = None
    protocol: str = "http/protobuf"
    clock: Callable[[], datetime] = _read_utc_clock


class Conversations:
    def __init__(self) -> None:
        self._session_by_agent: dict[str, str] = {}

    def conversation(self, agent_id: str) -> str | None:
        return self._session_by_agent.get(agent_id)

    def set_conversation(self, agent_id: str, handle: str | None) -> None:
        if handle is None:
            self._session_by_agent.pop(agent_id, None)
        else:
            self._session_by_agent[agent_id] = handle

    def remember(self, agent_id: str, session_id: str | None) -> None:
        if session_id:
            self._session_by_agent[agent_id] = session_id


class StderrTail:
    def __init__(self, limit: int = STDERR_TAIL) -> None:
        self._limit = limit
        self._tail = b""

    async def drain(self, stderr: asyncio.StreamReader | None) -> None:
        if stderr is None:
            return
        while chunk := await stderr.read(self._limit):
            self._tail = (self._tail + chunk)[-self._limit :]

    def read(self) -> str:
        return self._tail.decode(errors="replace").strip()


@dataclass(frozen=True)
class CliCommand:
    args: tuple[str, ...]
    env: Mapping[str, str]
    cwd: str
    missing_hint: str
    process_tag: str = field(kw_only=True)
    place: ContainerPlace = field(kw_only=True)


async def started(
    stack: contextlib.AsyncExitStack, spawner: Spawner, command: CliCommand, stdin: int
) -> RunningProcess:
    """``command``'s CLI, stopped with whatever it started when ``stack`` closes. Raises
    :class:`RuntimeError` saying why when it can't start."""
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
                    limit=MAX_TURN_LINE_BYTES,
                    memory_watch="watched",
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
    crash: Callable[[int, str, ProcessEnding], Exception],
) -> AsyncIterator[Event]:
    """The events ``events`` reads from the CLI ``process``'s stdout until it exits, its stderr
    drained meanwhile and no longer however this ends. Raises ``crash`` of its exit status, its
    stderr's tail and how it ended if it exits without an event finishing the turn."""
    stdout, stderr_pipe = _pipes(process)
    tail = StderrTail()
    stderr = asyncio.create_task(tail.drain(stderr_pipe))
    try:
        finished = False
        async for event in events(stdout):
            finished = finished or isinstance(event, TurnFinished)
            yield event
        status = await process.wait()
        if not finished:
            await stderr
            raise crash(status, tail.read(), process.ending)
    finally:
        await stop(stderr)


def _pipes(
    process: RunningProcess,
) -> tuple[asyncio.StreamReader, asyncio.StreamReader]:
    assert process.stdout and process.stderr
    return process.stdout, process.stderr


class Crashed(RuntimeError):
    """Raised when the CLI ran but exited without finishing the turn."""


def crashed(
    program: str, status: int, stderr: str, ending: ProcessEnding
) -> Crashed | KilledForMemory:
    match ending:
        case "killed_for_memory":
            return KilledForMemory(stderr or f"{program} was killed for memory")
        case "exited":
            return Crashed(stderr or f"{program} exited with status {status}")
        case _:
            assert_never(ending)


def finish_uncounted(
    note: IncompleteUsageNote, turn_id: str, reason: TurnEndReason, usage: Usage | None
) -> list[Event]:
    """The ``TurnFinished`` of a turn ending before its runtime counted it, carrying the
    ``usage`` reported so far, after telling ``note`` its usage is incomplete; none when nothing
    was reported."""
    if usage is None:
        return []
    note(turn_id)
    return [TurnFinished(turn_id=turn_id, reason=reason, usage=usage)]
