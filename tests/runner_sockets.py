"""Talking to a runner's server over its Unix socket, as a test's client: sending a request and
the frames of an ``exec`` session, and reading the runner's frames back."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from orbit.agent.domain.memory import Memory
from orbit.agent.external.podman_runner import PodmanRunner
from orbit.agent.external.runner_server import Registries, RemoteRegistries, serve_runner
from orbit.execution.cancelling import stop

WAIT = 10
"""Seconds a test waits, at most, for the runner to answer."""


def find_no_capacity() -> Memory | None:
    """No capacity, as a runner that can't read its memory finds."""
    return None


@asynccontextmanager
async def served(
    socket_path: Path,
    podman_runner: PodmanRunner,
    find_capacity: Callable[[], Memory | None] = find_no_capacity,
    registries: Registries = RemoteRegistries(),  # noqa: B008 - frozen, so shared safely.
) -> AsyncIterator[asyncio.Task[None]]:
    """The runner serving on ``socket_path`` through ``podman_runner``, its capacity what
    ``find_capacity`` finds and its registries ``registries``, by default a remote Podman's so
    no test writes the real drop-in, once it listens; stopped when the block ends."""
    listening = asyncio.Event()
    task = asyncio.create_task(
        serve_runner(
            socket_path, podman_runner, lambda _: listening.set(), find_capacity, registries
        )
    )
    try:
        waiting = asyncio.create_task(listening.wait())
        await asyncio.wait({waiting, task}, timeout=WAIT, return_when=asyncio.FIRST_COMPLETED)
        waiting.cancel()
        if task.done():
            task.result()
        yield task
    finally:
        await stop(task)


def encode(message: dict[str, Any]) -> bytes:
    """``message`` as one line of the wire."""
    return json.dumps(message).encode() + b"\n"


async def read_frames(reader: asyncio.StreamReader) -> list[dict[str, Any]]:
    """Every frame the runner sends until it closes the connection."""
    output = await asyncio.wait_for(reader.read(), WAIT)
    return [json.loads(line) for line in output.splitlines()]


async def ask(socket_path: Path, line: bytes) -> list[dict[str, Any]]:
    """The frames the runner on ``socket_path`` answers the request ``line`` with."""
    reader, writer = await asyncio.open_unix_connection(str(socket_path))
    try:
        writer.write(line)
        await writer.drain()
        return await read_frames(reader)
    finally:
        writer.close()
