from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path

import pytest

from orbit.agent.application.ports import HabitatRuntime, RuntimeFailed
from orbit.agent.domain.cgroup_memory import NO_PEAKS
from orbit.agent.domain.containers import ContainerSpec, RunNetwork
from tests.habitat_fakes import Answer, FakeBuildRuntime
from tests.local_runtime import LocalRuntime
from tests.runtime_fakes import FakeHabitatRuntime

LABELS = {"orbit.workspace": "w1"}


def spec_labelled(labels: dict[str, str]) -> ContainerSpec:
    return ContainerSpec(
        image="localhost/w1:slice",
        user="agent",
        binds=(),
        env={"GREETING": "hello"},
        network=RunNetwork("w1"),
        memory=None,
        labels=labels,
    )


async def answered_runtime() -> tuple[HabitatRuntime, str]:
    runtime = FakeBuildRuntime()
    runtime.answers = lambda _: Answer(0, "hello")
    return runtime, (await runtime.start(spec_labelled(LABELS))).container_id


async def local_runtime() -> tuple[HabitatRuntime, str]:
    runtime = LocalRuntime()
    return runtime, (await runtime.start(spec_labelled(LABELS))).container_id


async def host_runtime() -> tuple[HabitatRuntime, str]:
    return FakeHabitatRuntime(), "c1"


CONTAINING: dict[str, Callable[[], HabitatRuntime]] = {
    "local": LocalRuntime,
    "paper": FakeBuildRuntime,
}

RUNNING: dict[str, Callable[[], Awaitable[tuple[HabitatRuntime, str]]]] = {
    "local": local_runtime,
    "host": host_runtime,
    "paper": answered_runtime,
}


@pytest.mark.parametrize("make", CONTAINING.values(), ids=CONTAINING.keys())
async def test_a_started_container_is_listed_by_its_labels_until_it_is_stopped(
    make: Callable[[], HabitatRuntime],
) -> None:
    runtime = make()
    started = await runtime.start(spec_labelled(LABELS))
    other = await runtime.start(spec_labelled({"orbit.workspace": "w2"}))
    listed = [info.id for info in await runtime.list_containers(LABELS)]
    await runtime.stop(started.container_id)
    assert listed == [started.container_id]
    assert started.address is not None
    assert [info.id for info in await runtime.list_containers({})] == [other.container_id]


@pytest.mark.parametrize("make", CONTAINING.values(), ids=CONTAINING.keys())
async def test_a_prune_stops_only_the_containers_carrying_its_labels(
    make: Callable[[], HabitatRuntime],
) -> None:
    runtime = make()
    await runtime.start(spec_labelled(LABELS))
    other = await runtime.start(spec_labelled({"orbit.workspace": "w2"}))
    await runtime.prune(LABELS)
    assert [info.id for info in await runtime.list_containers({})] == [other.container_id]


@pytest.mark.parametrize("make", CONTAINING.values(), ids=CONTAINING.keys())
async def test_stopping_a_pod_stops_every_container_it_holds(
    make: Callable[[], HabitatRuntime],
) -> None:
    runtime = make()
    pod = await runtime.start_pod([spec_labelled(LABELS), spec_labelled(LABELS)], LABELS)
    listed = [info.id for info in await runtime.list_containers(LABELS)]
    await runtime.stop_pod(pod.pod_id)
    assert listed == list(pod.container_ids)
    assert await runtime.list_containers(LABELS) == []


@pytest.mark.parametrize("make", RUNNING.values(), ids=RUNNING.keys())
async def test_a_command_reports_what_it_prints_and_how_it_exits(
    make: Callable[[], Awaitable[tuple[HabitatRuntime, str]]], tmp_path: Path
) -> None:
    runtime, container_id = await make()
    async with runtime.spawn(container_id, ["echo", "hello"], str(tmp_path), {}) as process:
        output, _ = await process.communicate()
    assert (output.strip(), process.returncode) == (b"hello", 0)


@pytest.mark.parametrize("make", CONTAINING.values(), ids=CONTAINING.keys())
async def test_memory_use_is_none_for_a_container_stopped_or_never_started(
    make: Callable[[], HabitatRuntime],
) -> None:
    runtime = make()
    started = await runtime.start(spec_labelled(LABELS))
    await runtime.stop(started.container_id)
    assert await runtime.read_memory_use(started.container_id) == NO_PEAKS
    assert await runtime.read_memory_use("stranger") == NO_PEAKS


@pytest.mark.parametrize("make", CONTAINING.values(), ids=CONTAINING.keys())
async def test_cpu_use_is_none_for_a_fresh_container_and_refused_once_it_is_stopped(
    make: Callable[[], HabitatRuntime],
) -> None:
    runtime = make()
    started = await runtime.start(spec_labelled(LABELS))
    assert await runtime.read_cpu_use(started.container_id) == timedelta()
    await runtime.stop(started.container_id)
    with pytest.raises(RuntimeFailed):
        await runtime.read_cpu_use(started.container_id)
