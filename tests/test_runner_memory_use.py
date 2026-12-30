import asyncio
import json
from dataclasses import replace
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.domain.cgroup_memory import (
    MEMORY_EVENTS,
    MEMORY_SAMPLE_INTERVAL,
    MEMORY_STAT,
    MEMORY_SWAP_CURRENT,
    NO_PEAKS,
    MemoryPeaks,
)
from orbit.agent.domain.containers import RUNNER_LABEL, ContainerSpec
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.runner_rules import build_memory_sample_arguments
from orbit.agent.external.podman_runner import ContainerRefused, PodmanFailed, PodmanRunner
from orbit.agent.external.runner_client import RunnerClient
from tests.background_fakes import GatedSleep
from tests.podman_calls import fake_podman_command, read_calls, write_scenario
from tests.runner_sockets import served
from tests.waiting import eventually, never_awaited

RUNNER_ID = "testrunner"

TURN = ContainerSpec(
    image="debian",
    user="root",
    binds=(),
    env={},
    network="none",
    memory=None,
    labels={},
    kind="turn",
)

MEGABYTE = convert_megabytes(1).bytes


def sampled(anon_mb: int, swap_mb: int, at_limit: int) -> dict[str, str]:
    return {
        "stdout": f"== {MEMORY_STAT}\nanon {anon_mb * MEGABYTE}\nfile 4096\n"
        f"== {MEMORY_SWAP_CURRENT}\n{swap_mb * MEGABYTE}\n"
        f"== {MEMORY_EVENTS}\nlow 0\nhigh 0\nmax {at_limit}\noom 0\noom_kill 0\n"
    }


def peaks(anon_mb: int, swap_mb: int, at_limit: int) -> MemoryPeaks:
    return MemoryPeaks(convert_megabytes(anon_mb), convert_megabytes(swap_mb), at_limit)


GONE = {"exit": 125, "stderr": "Error: no such container t1"}

LISTED = {
    "stdout": json.dumps(
        [{"Id": "t1", "Image": "debian", "Labels": {RUNNER_LABEL: RUNNER_ID}, "State": "running"}]
    )
}

NOT_LISTED = {"stdout": "[]"}


def make_runner(
    tmp_path: Path, exec_answers: list[dict[str, Any]], **scenario_parts: Any
) -> tuple[PodmanRunner, Path, GatedSleep]:
    own = {"Id": "t1", "Image": "debian", "Labels": {RUNNER_LABEL: RUNNER_ID}}
    scenario = write_scenario(
        tmp_path,
        {
            "run": {"stdout": "t1\n"},
            "ps": {"stdout": json.dumps([{**own, "State": "running"}])},
            "exec": exec_answers,
            **scenario_parts,
        },
    )
    sleep = GatedSleep()
    runner = PodmanRunner(fake_podman_command(scenario), RUNNER_ID, [], sleep=sleep)
    return runner, scenario, sleep


def count_samples(scenario: Path, container_id: str = "t1") -> int:
    return read_calls(scenario).count(list(build_memory_sample_arguments(container_id)))


def count_listings(scenario: Path) -> int:
    return sum(call[0] == "ps" for call in read_calls(scenario))


async def is_sleeping(sleep: GatedSleep) -> bool:
    return sleep.sleeping


async def take_sample(sleep: GatedSleep) -> None:
    await eventually(lambda: sleep.sleeping)
    taken = len(sleep.lengths)
    sleep.wake()
    await eventually(lambda: len(sleep.lengths) == taken + 1 and sleep.sleeping)


async def test_a_turn_reports_the_highest_use_of_its_samples_and_one_more_as_asked(
    tmp_path: Path,
) -> None:
    answers = [sampled(200, 0, 0), sampled(150, 30, 2), sampled(120, 10, 5)]
    runner, scenario, sleep = make_runner(tmp_path, answers)
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        client = RunnerClient(socket_path)
        container_id = (await client.start(TURN)).container_id
        await take_sample(sleep)
        await take_sample(sleep)
        reported = await client.read_memory_use(container_id)

    assert reported == peaks(200, 30, 5)
    assert sleep.lengths[:2] == [MEMORY_SAMPLE_INTERVAL, MEMORY_SAMPLE_INTERVAL]
    assert timedelta(seconds=10) == MEMORY_SAMPLE_INTERVAL
    assert count_samples(scenario) == 3


async def test_an_unknown_container_reports_no_use_reading_nothing(tmp_path: Path) -> None:
    runner, scenario, _ = make_runner(tmp_path, [sampled(200, 0, 0)])
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        reported = await RunnerClient(socket_path).read_memory_use("stranger")

    assert reported == NO_PEAKS
    assert count_samples(scenario, "stranger") == 0


async def test_a_container_that_isnt_a_turn_is_not_sampled(tmp_path: Path) -> None:
    runner, scenario, sleep = make_runner(tmp_path, [sampled(200, 0, 0)])

    container_id = (await runner.start(replace(TURN, kind="check"))).container_id
    reported = await runner.read_memory_use(container_id)
    await runner.close()

    assert (reported, sleep.lengths, count_samples(scenario)) == (NO_PEAKS, [], 0)


async def test_an_unreadable_sample_keeps_the_use_sampled_before(tmp_path: Path) -> None:
    runner, _, sleep = make_runner(tmp_path, [sampled(200, 4, 1), {"exit": 1}, {"exit": 1}])

    container_id = (await runner.start(TURN)).container_id
    await take_sample(sleep)
    await take_sample(sleep)
    reported = await runner.read_memory_use(container_id)
    await runner.close()

    assert reported == peaks(200, 4, 1)


async def test_a_turn_whose_cgroup_cant_be_read_reports_no_use(tmp_path: Path) -> None:
    runner, scenario, _ = make_runner(tmp_path, [{"exit": 125, "stderr": "no such container"}])

    container_id = (await runner.start(TURN)).container_id
    reported = await runner.read_memory_use(container_id)
    await runner.close()

    assert (reported, count_samples(scenario)) == (NO_PEAKS, 1)


async def test_a_stopped_turn_is_forgotten_and_no_longer_sampled(tmp_path: Path) -> None:
    runner, scenario, sleep = make_runner(tmp_path, [sampled(200, 0, 0)])

    container_id = (await runner.start(TURN)).container_id
    await take_sample(sleep)
    await runner.stop(container_id)
    await eventually(lambda: not sleep.sleeping)
    reported = await runner.read_memory_use(container_id)

    assert (reported, count_samples(scenario)) == (NO_PEAKS, 1)


async def test_a_pruned_turn_is_forgotten_and_no_longer_sampled(tmp_path: Path) -> None:
    runner, scenario, sleep = make_runner(tmp_path, [sampled(200, 0, 0)])

    container_id = (await runner.start(TURN)).container_id
    await eventually(lambda: sleep.sleeping)
    await runner.prune({})
    await eventually(lambda: not sleep.sleeping)

    assert (await runner.read_memory_use(container_id), count_samples(scenario)) == (NO_PEAKS, 0)


async def test_a_runner_that_stops_serving_stops_sampling(tmp_path: Path) -> None:
    runner, _, sleep = make_runner(tmp_path, [sampled(200, 0, 0)])
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).start(TURN)
        await eventually(lambda: sleep.sleeping)

    assert not sleep.sleeping


async def test_a_turn_stopped_while_its_last_sample_is_read_reports_no_use(
    tmp_path: Path,
) -> None:
    gate = tmp_path / "sampled"
    runner, _, _ = make_runner(tmp_path, [sampled(200, 0, 0)], gates={"exec": str(gate)})

    container_id = (await runner.start(TURN)).container_id
    reading = asyncio.create_task(runner.read_memory_use(container_id))
    await eventually(lambda: Path(f"{gate}.claimed").exists())
    await runner.stop(container_id)
    gate.touch()
    reported = await asyncio.wait_for(reading, 5)
    await runner.close()

    assert reported == NO_PEAKS


async def test_a_turn_removed_outside_the_runner_is_no_longer_sampled_nor_reported(
    tmp_path: Path,
) -> None:
    runner, scenario, sleep = make_runner(tmp_path, [sampled(200, 0, 0), GONE], ps=NOT_LISTED)

    container_id = (await runner.start(TURN)).container_id
    await take_sample(sleep)
    sleep.wake()
    await eventually(lambda: count_listings(scenario) == 1)
    await never_awaited(partial(is_sleeping, sleep), window=0.5)
    reported = await runner.read_memory_use(container_id)
    await runner.close()

    assert (reported, count_samples(scenario), len(sleep.lengths)) == (NO_PEAKS, 2, 2)


async def test_a_failed_sample_of_a_turn_still_running_keeps_sampling_and_its_use(
    tmp_path: Path,
) -> None:
    answers: list[dict[str, Any]] = [sampled(200, 4, 1), {"exit": 1}, sampled(100, 0, 0)]
    runner, scenario, sleep = make_runner(tmp_path, answers)

    container_id = (await runner.start(TURN)).container_id
    await take_sample(sleep)
    await take_sample(sleep)
    await take_sample(sleep)
    reported = await runner.read_memory_use(container_id)
    await runner.close()

    assert (reported, count_samples(scenario)) == (peaks(200, 4, 1), 4)


async def test_a_failed_sample_whose_container_cant_be_listed_keeps_sampling(
    tmp_path: Path,
) -> None:
    answers: list[dict[str, Any]] = [sampled(200, 4, 1), {"exit": 1}, sampled(100, 0, 0)]
    runner, scenario, sleep = make_runner(tmp_path, answers, ps={"exit": 1})

    container_id = (await runner.start(TURN)).container_id
    await take_sample(sleep)
    await take_sample(sleep)
    reported = await runner.read_memory_use(container_id)
    await runner.close()

    assert (reported, count_samples(scenario)) == (peaks(200, 4, 1), 3)


async def test_stopping_a_vanished_turn_refuses_and_forgets_its_sampling(tmp_path: Path) -> None:
    runner, scenario, sleep = make_runner(tmp_path, [sampled(200, 0, 0)], ps=NOT_LISTED)

    container_id = (await runner.start(TURN)).container_id
    await take_sample(sleep)
    with pytest.raises(ContainerRefused):
        await runner.stop(container_id)
    await eventually(lambda: not sleep.sleeping)

    assert (await runner.read_memory_use(container_id), count_samples(scenario)) == (NO_PEAKS, 1)


async def test_a_turn_that_vanishes_as_it_is_removed_fails_the_stop_and_is_forgotten(
    tmp_path: Path,
) -> None:
    runner, scenario, sleep = make_runner(
        tmp_path, [sampled(200, 0, 0)], ps=[LISTED, NOT_LISTED], rm=GONE
    )

    container_id = (await runner.start(TURN)).container_id
    await take_sample(sleep)
    with pytest.raises(PodmanFailed):
        await runner.stop(container_id)
    await eventually(lambda: not sleep.sleeping)

    assert (await runner.read_memory_use(container_id), count_samples(scenario)) == (NO_PEAKS, 1)


async def test_a_turn_still_running_whose_removal_fails_is_still_sampled(tmp_path: Path) -> None:
    runner, _, sleep = make_runner(tmp_path, [sampled(200, 0, 0)], rm={"exit": 1})

    container_id = (await runner.start(TURN)).container_id
    await take_sample(sleep)
    with pytest.raises(PodmanFailed):
        await runner.stop(container_id)
    await take_sample(sleep)
    reported = await runner.read_memory_use(container_id)
    await runner.close()

    assert reported == peaks(200, 0, 0)
