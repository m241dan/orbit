import asyncio
import json
import sys
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.external.podman_runner import ContainerRefused, PodmanRunner
from tests.real_podman import IMAGE, TEST_LABEL, PodmanRun, needs_podman

FAKE_PODMAN = Path(__file__).parent / "fake_podman.py"

STATS = "1 (sleep) S 0 1 1 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 500 1000 200\n"

UNKNOWN = "f" * 64

WAIT = 20


@dataclass(frozen=True)
class Runners:
    own: PodmanRunner
    other: PodmanRunner
    spec: ContainerSpec


def make_spec(label: str) -> ContainerSpec:
    return ContainerSpec(
        image=IMAGE,
        user="root",
        binds=(),
        env={},
        network="none",
        memory=None,
        labels={TEST_LABEL: label},
    )


def make_stand_in(tmp_path: Path) -> tuple[str, ...]:
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps({"exec": {"stdout": STATS}}))
    Path(f"{scenario_path}.containers").write_text("[]")
    return (sys.executable, str(FAKE_PODMAN), str(scenario_path))


@pytest.fixture(params=["stand-in", pytest.param("real", marks=[pytest.mark.podman, needs_podman])])
async def runners(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[Runners]:
    """Two runners of their own on the stand-in ``podman`` and on the test Podman, whose
    containers are removed when the test ends."""
    if request.param == "stand-in":
        podman, label = make_stand_in(tmp_path), "stand-in"
    else:
        run: PodmanRun = request.getfixturevalue("test_podman")
        podman, label = run.podman, run.run_id
    suffix = uuid.uuid4().hex
    own = PodmanRunner(podman, f"own{suffix}", [])
    other = PodmanRunner(podman, f"other{suffix}", [])
    try:
        yield Runners(own, other, make_spec(label))
    finally:
        await own.remove_leftovers()
        await other.remove_leftovers()


async def refuse_everywhere(runner: PodmanRunner, container_id: str) -> None:
    with pytest.raises(ContainerRefused, match="isn't one of runner"):
        async with runner.exec(container_id, ["true"], "/", {}):
            pass  # pragma: no cover
    with pytest.raises(ContainerRefused, match="isn't one of runner"):
        await runner.list_processes(container_id)
    with pytest.raises(ContainerRefused, match="isn't one of runner"):
        await runner.stop(container_id)


async def test_a_runner_runs_in_lists_and_stops_its_own_container(runners: Runners) -> None:
    container_id = (await runners.own.start(runners.spec)).container_id

    async with runners.own.exec(container_id, ["true"], "/", {}) as process:
        await asyncio.wait_for(process.communicate(b""), WAIT)
    processes = await runners.own.list_processes(container_id)
    await runners.own.stop(container_id)

    assert process.returncode == 0
    assert processes


async def test_another_runners_container_is_refused_and_left_running(runners: Runners) -> None:
    container_id = (await runners.other.start(runners.spec)).container_id

    await refuse_everywhere(runners.own, container_id)

    assert [info.id for info in await runners.other.list_containers({})] == [container_id]


async def test_an_unknown_id_is_refused(runners: Runners) -> None:
    await runners.own.start(runners.spec)

    await refuse_everywhere(runners.own, UNKNOWN)


async def test_the_start_of_an_own_containers_id_is_refused(runners: Runners) -> None:
    container_id = (await runners.own.start(runners.spec)).container_id

    await refuse_everywhere(runners.own, container_id[:12])
