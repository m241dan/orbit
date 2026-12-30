import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from orbit.agent.application.ports import ProcessReading, RuntimeFailed
from orbit.agent.external.runner_client import RunnerClient
from orbit.agent.external.runner_wire import (
    ExitedFrame,
    RefusedFrame,
    describe_invalid,
    encode_frame,
)

WAIT = 10


class OlderExecRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)

    request: Literal["exec"]
    container_id: str
    command: tuple[str, ...]
    cwd: str
    env: dict[str, str] = Field(default_factory=dict)


async def _answer_as_older_runner(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    line = await reader.readline()
    try:
        OlderExecRequest.model_validate_json(line, strict=False)
        writer.write(encode_frame(ExitedFrame(status=0)))
    except ValidationError as error:
        writer.write(encode_frame(RefusedFrame(reason=describe_invalid(error))))
    await writer.drain()
    writer.close()


@asynccontextmanager
async def _older_runner(socket_path: Path) -> AsyncIterator[None]:
    server = await asyncio.start_unix_server(_answer_as_older_runner, str(socket_path))
    try:
        yield
    finally:
        server.close()
        await server.wait_closed()


async def _run_watched(socket_path: Path) -> int | str:
    client = RunnerClient(socket_path)
    try:
        async with client.spawn(
            "c1", ["true"], "/", {}, ProcessReading(memory_watch="watched")
        ) as process:
            return await asyncio.wait_for(process.wait(), WAIT)
    except RuntimeFailed as failed:
        return str(failed)


async def test_a_watched_exec_like_an_agent_turn_still_runs_on_a_runner_a_version_older(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "runner.sock"
    async with _older_runner(socket_path):
        outcome = await _run_watched(socket_path)
    assert outcome == 0, json.dumps(outcome)
