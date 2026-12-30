import asyncio
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from orbit.agent.domain.cgroup_memory import ProcessEnding
from orbit.agent.domain.containers import RUNNER_LABEL
from orbit.agent.external.podman_runner import PodmanRunner, RunnerSettings
from tests.podman_calls import fake_podman_command, write_scenario

RUNNER_ID = "testrunner"
OWN = {"Id": "own", "Image": "debian", "Labels": {RUNNER_LABEL: RUNNER_ID}, "State": "running"}


async def wait_not(duration: timedelta) -> None:
    pass


def make_runner(tmp_path: Path, exec_answers: list[dict[str, Any]]) -> PodmanRunner:
    scenario = {"ps": {"stdout": json.dumps([OWN])}, "exec": exec_answers}
    scenario_path = write_scenario(tmp_path, scenario)
    return PodmanRunner(
        fake_podman_command(scenario_path), RUNNER_ID, [], RunnerSettings(0), wait_not
    )


def memory_events(oom_kill: int) -> dict[str, Any]:
    return {"stdout": f"low 0\nhigh 0\nmax 4\noom 1\noom_kill {oom_kill}\n"}


async def watch_ending(runner: PodmanRunner) -> tuple[int | None, ProcessEnding]:
    async with runner.watch_exec("own", ["true"], "/", {}) as watched:
        await asyncio.wait_for(watched.process.communicate(), 10)
        return watched.process.returncode, await watched.read_ending()


async def test_an_exec_exiting_1_while_another_process_was_oom_killed_exited(
    tmp_path: Path,
) -> None:
    runner = make_runner(tmp_path, [memory_events(0), {"exit": 1}, memory_events(1)])

    assert await watch_ending(runner) == (1, "exited")
