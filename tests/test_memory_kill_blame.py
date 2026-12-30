import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.domain.cgroup_memory import ProcessEnding
from orbit.agent.domain.containers import RUNNER_LABEL
from orbit.agent.external.podman_runner import PodmanRunner, RunnerSettings
from orbit.execution import ignore_awaited
from tests.podman_calls import fake_podman_command, write_scenario

RUNNER_ID = "testrunner"
OWN = {"Id": "own", "Image": "debian", "Labels": {RUNNER_LABEL: RUNNER_ID}, "State": "running"}


def memory_events(oom_kill: int) -> dict[str, Any]:
    return {"stdout": f"low 0\nhigh 0\nmax 4\noom 1\noom_kill {oom_kill}\n"}


def make_runner(tmp_path: Path, status: int) -> PodmanRunner:
    exec_answers = [memory_events(0), {"exit": status}, memory_events(1)]
    scenario_path = write_scenario(
        tmp_path, {"ps": {"stdout": json.dumps([OWN])}, "exec": exec_answers}
    )
    return PodmanRunner(
        fake_podman_command(scenario_path), RUNNER_ID, [], RunnerSettings(0), ignore_awaited
    )


async def watch_ending(runner: PodmanRunner) -> tuple[int | None, ProcessEnding]:
    async with runner.watch_exec("own", ["true"], "/", {}) as watched:
        await asyncio.wait_for(watched.process.communicate(), 10)
        return watched.process.returncode, await watched.read_ending()


@pytest.mark.parametrize("status", [0, 1])
async def test_a_watched_exec_not_sigkilled_exited_though_the_oom_kill_count_rose(
    tmp_path: Path, status: int
) -> None:
    runner = make_runner(tmp_path, status)

    assert await watch_ending(runner) == (status, "exited")
