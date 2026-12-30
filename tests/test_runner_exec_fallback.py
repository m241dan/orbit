import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import ProcessReading, RuntimeFailed
from orbit.agent.external.runner_client import RunnerClient
from orbit.agent.external.runner_wire import (
    ExitedFrame,
    RefusedFrame,
    encode_frame,
)
from tests.runner_sockets import WAIT

OLDER_RUNNER_REFUSAL = "memory_watch: Extra inputs are not permitted"


@asynccontextmanager
async def answering_execs(socket_path: Path, refusal: str) -> AsyncIterator[list[dict[str, Any]]]:
    """Refuses with ``refusal`` each exec asking for a memory watch, runs the others as ``true``
    would, and records every request."""
    requests: list[dict[str, Any]] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        request = json.loads(await reader.readline())
        requests.append(request)
        watched = "memory_watch" in request
        answer = RefusedFrame(reason=refusal) if watched else ExitedFrame(status=0)
        writer.write(encode_frame(answer))
        await writer.drain()
        writer.close()

    server = await asyncio.start_unix_server(handle, str(socket_path))
    try:
        yield requests
    finally:
        server.close()
        await server.wait_closed()


async def test_a_watched_spawn_a_runner_a_version_older_refuses_runs_unwatched(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "r.sock"

    async with (
        answering_execs(socket_path, OLDER_RUNNER_REFUSAL) as requests,
        RunnerClient(socket_path).spawn(
            "own", ["true"], "/", {}, ProcessReading(memory_watch="watched")
        ) as process,
    ):
        status = await asyncio.wait_for(process.wait(), WAIT)

    assert (status, process.ending) == (0, "exited")
    assert [request.get("memory_watch") for request in requests] == ["watched", None]


async def test_a_watched_spawn_refused_for_another_reason_fails_as_it_opens_unretried(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "r.sock"

    async with answering_execs(socket_path, "cwd: the path isn't absolute") as requests:
        with pytest.raises(RuntimeFailed, match="The runner refused: cwd: the path isn't"):
            async with RunnerClient(socket_path).spawn(
                "own", ["true"], "/", {}, ProcessReading(memory_watch="watched")
            ):
                pass

    assert len(requests) == 1
