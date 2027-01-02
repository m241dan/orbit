import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from orbit.agent.application.ports import RuntimeFailed
from orbit.agent.domain.cgroup_cpu import CPU_STAT
from orbit.agent.domain.containers import RUNNER_LABEL
from orbit.agent.domain.runner_rules import build_cpu_stat_arguments
from orbit.agent.external.podman_runner import PodmanRunner
from orbit.agent.external.runner_client import RunnerClient
from orbit.agent.external.runner_wire import (
    MemoryUseFrame,
    RefusedFrame,
    describe_invalid,
    encode_frame,
)
from tests.podman_calls import fake_podman_command, read_calls, write_scenario
from tests.runner_sockets import ask, encode, served

RUNNER_ID = "testrunner"

REAL_CPU_STAT = "usage_usec 1843217\nuser_usec 1204511\nsystem_usec 638706\nnr_periods 0\n"

OWN = {"Id": "t1", "Image": "debian", "Labels": {RUNNER_LABEL: RUNNER_ID}, "State": "running"}


def make_runner(tmp_path: Path, exec_answer: dict[str, Any], own: bool = True) -> PodmanRunner:
    listed = [OWN] if own else []
    scenario = write_scenario(tmp_path, {"ps": {"stdout": json.dumps(listed)}, "exec": exec_answer})
    return PodmanRunner(fake_podman_command(scenario), RUNNER_ID, [])


async def read_through_socket(tmp_path: Path, runner: PodmanRunner, container_id: str) -> timedelta:
    socket_path = tmp_path / "r.sock"
    async with served(socket_path, runner):
        return await RunnerClient(socket_path).read_cpu_use(container_id)


async def test_a_containers_cpu_use_is_its_cpu_stats_usage_read_through_the_socket(
    tmp_path: Path,
) -> None:
    runner = make_runner(tmp_path, {"stdout": REAL_CPU_STAT})

    used = await read_through_socket(tmp_path, runner, "t1")

    assert used == timedelta(microseconds=1843217)
    assert list(build_cpu_stat_arguments("t1")) in read_calls(tmp_path / "scenario.json")


async def test_a_container_that_isnt_the_runners_is_refused_unread(tmp_path: Path) -> None:
    runner = make_runner(tmp_path, {"stdout": REAL_CPU_STAT}, own=False)

    with pytest.raises(RuntimeFailed, match="The runner refused"):
        await read_through_socket(tmp_path, runner, "t1")

    assert list(build_cpu_stat_arguments("t1")) not in read_calls(tmp_path / "scenario.json")


async def test_a_container_without_a_cpu_stat_fails_the_read(tmp_path: Path) -> None:
    missing = {"exit": 2, "stderr": f"sh: can't open {CPU_STAT}: no such file"}
    runner = make_runner(tmp_path, missing)

    with pytest.raises(RuntimeFailed, match="couldn't carry out the request"):
        await read_through_socket(tmp_path, runner, "t1")


@pytest.mark.parametrize(
    "printed",
    ["user_usec 5\n", "usage_usec -5\n", "usage_usec 1.5\n", "usage_usec 5\nusage_usec 6\n"],
)
async def test_a_cpu_stat_without_one_whole_usage_fails_the_read(
    tmp_path: Path, printed: str
) -> None:
    runner = make_runner(tmp_path, {"stdout": printed})

    with pytest.raises(RuntimeFailed, match=r"what isn't a cgroup cpu\.stat"):
        await read_through_socket(tmp_path, runner, "t1")


async def test_a_runner_answering_memory_use_sends_no_cpu_figure_an_older_client_would_refuse(
    tmp_path: Path,
) -> None:
    runner = make_runner(tmp_path, {"stdout": REAL_CPU_STAT})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        answer = await ask(socket_path, encode({"request": "memory_use", "container_id": "t1"}))

    assert answer == [
        MemoryUseFrame(highest_anon_bytes=0, highest_swap_bytes=0, times_at_limit=0).model_dump()
    ]


class _OlderClosed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class OlderMemoryUseRequest(_OlderClosed):
    request: Literal["memory_use"]
    container_id: str


class OlderCapacityRequest(_OlderClosed):
    request: Literal["capacity"]


OLDER_REQUEST: TypeAdapter[OlderMemoryUseRequest | OlderCapacityRequest] = TypeAdapter(
    Annotated[OlderMemoryUseRequest | OlderCapacityRequest, Field(discriminator="request")]
)


def read_as_older_runner(line: bytes) -> RefusedFrame:
    try:
        OLDER_REQUEST.validate_json(line, strict=False)
    except ValidationError as error:
        return RefusedFrame(reason=describe_invalid(error))
    return RefusedFrame(reason="unexpected")


@asynccontextmanager
async def older_runner(socket_path: Path) -> AsyncIterator[list[dict[str, Any]]]:
    requests: list[dict[str, Any]] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        line = await reader.readline()
        requests.append(json.loads(line))
        writer.write(encode_frame(read_as_older_runner(line)))
        await writer.drain()
        writer.close()

    server = await asyncio.start_unix_server(handle, str(socket_path))
    try:
        yield requests
    finally:
        server.close()
        await server.wait_closed()


async def test_a_runner_a_version_older_that_knows_no_cpu_request_fails_the_read(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "r.sock"

    async with older_runner(socket_path) as requests:
        with pytest.raises(RuntimeFailed, match="The runner refused"):
            await RunnerClient(socket_path).read_cpu_use("t1")

    assert requests == [{"request": "cpu_use", "container_id": "t1"}]
