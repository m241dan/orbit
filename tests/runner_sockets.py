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
    return None


@asynccontextmanager
async def served(
    socket_path: Path,
    podman_runner: PodmanRunner,
    find_capacity: Callable[[], Memory | None] = find_no_capacity,
    registries: Registries = RemoteRegistries(),  # noqa: B008 - frozen, so shared safely.
) -> AsyncIterator[asyncio.Task[None]]:
    """The runner serving on ``socket_path`` once it listens, stopped when the block ends; its
    ``registries`` are a remote Podman's by default, so no test writes the real drop-in."""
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
    return json.dumps(message).encode() + b"\n"


async def read_frames(reader: asyncio.StreamReader) -> list[dict[str, Any]]:
    output = await asyncio.wait_for(reader.read(), WAIT)
    return [json.loads(line) for line in output.splitlines()]


async def ask(socket_path: Path, line: bytes) -> list[dict[str, Any]]:
    reader, writer = await asyncio.open_unix_connection(str(socket_path))
    try:
        writer.write(line)
        await writer.drain()
        return await read_frames(reader)
    finally:
        writer.close()
