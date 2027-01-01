import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from orbit.agent.application.ports import RuntimeFailed
from orbit.agent.external.runner_client import RunnerClient
from orbit.agent.external.runner_wire import (
    ProcessesFrame,
    RefusedFrame,
    WireProcess,
    describe_invalid,
    encode_frame,
)


class _OlderClosed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class OlderProcessesRequest(_OlderClosed):
    request: Literal["processes"]
    container_id: str


class OlderListRequest(_OlderClosed):
    request: Literal["list"]
    labels: dict[str, str] = Field(default_factory=dict)


OLDER_REQUEST: TypeAdapter[OlderProcessesRequest | OlderListRequest] = TypeAdapter(
    Annotated[OlderProcessesRequest | OlderListRequest, Field(discriminator="request")]
)

LISTED = ProcessesFrame(processes=(WireProcess(pid=9, start_ticks=900, command="sleep 300"),))


def read_as_older_runner(line: bytes) -> RefusedFrame | ProcessesFrame:
    try:
        OLDER_REQUEST.validate_json(line, strict=False)
    except ValidationError as error:
        return RefusedFrame(reason=describe_invalid(error))
    return LISTED


@asynccontextmanager
async def answering(
    socket_path: Path, answer: Callable[[bytes], BaseModel] = read_as_older_runner
) -> AsyncIterator[list[dict[str, Any]]]:
    """Answers each request with ``answer`` of its line, and records every request."""
    requests: list[dict[str, Any]] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        line = await reader.readline()
        requests.append(json.loads(line))
        writer.write(encode_frame(answer(line)))
        await writer.drain()
        writer.close()

    server = await asyncio.start_unix_server(handle, str(socket_path))
    try:
        yield requests
    finally:
        server.close()
        await server.wait_closed()


async def test_a_runner_a_version_older_refusing_parents_is_asked_again_without_them(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "r.sock"

    async with answering(socket_path) as requests:
        processes = await RunnerClient(socket_path).list_processes("own")

    assert [(process.pid, process.parent_pid) for process in processes] == [(9, None)]
    assert [request.get("parents") for request in requests] == ["listed", None]


async def test_a_processes_request_refused_for_another_reason_fails_unretried(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "r.sock"

    def refuse(_: bytes) -> RefusedFrame:
        return RefusedFrame(reason="container_id: not this runner's")

    async with answering(socket_path, refuse) as requests:
        with pytest.raises(RuntimeFailed, match="not this runner's"):
            await RunnerClient(socket_path).list_processes("own")

    assert len(requests) == 1
