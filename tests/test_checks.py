"""Tests of running verification steps as processes, started through a spawner."""

import asyncio
import os
import sys
from pathlib import Path

import pytest

from orbit.agent.application.ports import (
    ContainerPlace,
    HostPlace,
)
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.agent.external.checks import build_step_runner
from orbit.agent.external.container_spawner import ContainerSpawner
from orbit.agent.external.processes import HostSpawner
from tests.agent_fakes import python_step
from tests.process_checks import DETACHED, gone
from tests.runtime_fakes import FakeHabitatRuntime
from tests.spawner_fakes import RecordingSpawner
from tests.waiting import eventually

run_on_host = build_step_runner(HostSpawner())


async def run_step(step: VerificationStep, root: str) -> StepOutcome:
    """How ``step`` came out, run on the host in ``root`` through :class:`HostSpawner`."""
    return await run_on_host(step, root, HostPlace())


async def test_step_passes_on_zero_exit_and_captures_both_streams() -> None:
    step = python_step("import sys; print('out'); print('err', file=sys.stderr)")
    outcome = await run_step(step, ".")
    assert isinstance(outcome, StepPassed)
    assert sorted(outcome.output.split()) == ["err", "out"]


async def test_step_fails_on_nonzero_exit() -> None:
    outcome = await run_step(python_step("import sys; print('3 failed'); sys.exit(1)"), ".")
    assert outcome == StepFailed("3 failed\n", 1)


async def test_a_failed_step_carries_its_exit_status() -> None:
    outcome = await run_step(python_step("import sys; sys.exit(3)"), ".")
    assert outcome == StepFailed("No output; exit status 3.", 3)


async def test_a_failure_without_output_says_so_with_the_exit_status() -> None:
    outcome = await run_step(python_step("import sys; sys.exit(2)"), ".")
    assert outcome == StepFailed("No output; exit status 2.", 2)


async def test_steps_run_with_colour_turned_off() -> None:
    outcome = await run_step(python_step("import os; print(os.environ['NO_COLOR'])"), ".")
    assert outcome == StepPassed("1\n")


async def test_missing_command_fails_the_step() -> None:
    step = VerificationStep(name="check", command=("orbit-no-such-command",))
    outcome = await run_step(step, ".")
    assert outcome == StepFailed(
        "Could not start 'orbit-no-such-command': no such program.",
        unstarted_program="orbit-no-such-command",
    )


async def test_missing_root_fails_the_step_naming_the_root(tmp_path: Path) -> None:
    missing = tmp_path / "gone"
    outcome = await run_step(python_step("pass"), str(missing))
    assert outcome == StepFailed(
        f"Could not start {sys.executable!r}: there's no directory {missing} to run it in."
    )


async def test_non_executable_command_fails_the_step(tmp_path: Path) -> None:
    script = tmp_path / "check.sh"
    script.write_text("#!/bin/sh\nexit 0\n")
    script.chmod(0o644)
    step = VerificationStep(name="check", command=(str(script),))
    outcome = await run_step(step, ".")
    assert outcome == StepFailed(f"Could not start {str(script)!r} in .: Permission denied.")


async def test_cancelling_a_step_kills_its_process(tmp_path: Path) -> None:
    started = tmp_path / "started"
    marker = f"import pathlib, time; pathlib.Path({str(started)!r}).touch(); time.sleep(60)"
    task = asyncio.create_task(run_step(python_step(marker), "."))
    await eventually(started.exists)
    task.cancel()
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=5)
    assert task.cancelled()


async def test_step_runs_in_the_directory_it_is_given(tmp_path: Path) -> None:
    outcome = await run_step(python_step("import os; print(os.getcwd())"), str(tmp_path))
    assert outcome == StepPassed(f"{tmp_path}\n")


async def test_a_step_that_sigkill_ends_is_killed() -> None:
    killer = (
        "import os, signal; print('building', flush=True); os.kill(os.getpid(), signal.SIGKILL)"
    )
    outcome = await run_step(python_step(killer), ".")
    assert outcome == StepKilled("building\n")


async def test_a_step_killed_without_output_says_so_with_the_exit_status() -> None:
    outcome = await run_step(python_step("import os, signal; os.kill(os.getpid(), 9)"), ".")
    assert outcome == StepKilled("No output; exit status -9.")


async def test_false_fails_and_true_passes() -> None:
    assert isinstance(await run_step(VerificationStep("f", ("false",)), "."), StepFailed)
    assert await run_step(VerificationStep("t", ("true",)), ".") == StepPassed("")


async def test_a_step_leaves_nothing_it_started_running() -> None:
    outcome = await run_step(python_step(DETACHED), ".")
    assert await gone(int(outcome.output))


async def test_a_step_in_a_container_fails_to_start_naming_the_container() -> None:
    place = ContainerPlace("c1", "/work/repo")
    outcome = await run_on_host(VerificationStep("t", ("true",)), ".", place)
    assert outcome == StepFailed(
        "Could not start 'true' in .: No habitat runtime is wired to start a command in"
        " container c1 at /work/repo."
    )


async def test_a_step_in_a_container_gets_only_colour_turned_off_for_its_environment() -> None:
    spawner = RecordingSpawner()
    await build_step_runner(spawner)(
        VerificationStep("t", ("true",)), ".", ContainerPlace("c1", "/work/repo")
    )
    [spawn] = spawner.spawns
    assert spawn.options.env == {"NO_COLOR": "1"}


async def test_a_step_on_the_host_gets_orbits_environment_with_colour_turned_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ORBIT_TEST_VARIABLE", "kept")
    spawner = RecordingSpawner()
    await build_step_runner(spawner)(VerificationStep("t", ("true",)), ".", HostPlace())
    [spawn] = spawner.spawns
    assert spawn.options.env == {**os.environ, "NO_COLOR": "1"}
    assert spawn.options.env["ORBIT_TEST_VARIABLE"] == "kept"


async def test_a_step_in_a_container_whose_runtime_fails_to_start_it_names_the_message() -> None:
    runtime = FakeHabitatRuntime("the runner at /run/orbit/runner.sock didn't answer")
    run_in_container = build_step_runner(ContainerSpawner(runtime, HostSpawner()))
    outcome = await run_in_container(
        VerificationStep("t", ("true",)), ".", ContainerPlace("c1", "/work/repo")
    )
    assert outcome == StepFailed(
        "Could not start 'true' in .: the runner at /run/orbit/runner.sock didn't answer."
    )


async def test_a_step_in_a_container_whose_runtime_refuses_it_running_names_the_message() -> None:
    runtime = FakeHabitatRuntime(running_failure="no container c1")
    run_in_container = build_step_runner(ContainerSpawner(runtime, HostSpawner()))
    outcome = await run_in_container(
        VerificationStep("t", ("true",)), ".", ContainerPlace("c1", "/work/repo")
    )
    assert outcome == StepFailed("Could not start 'true' in .: no container c1.")


async def test_a_step_in_a_container_writing_only_to_stderr_reports_it() -> None:
    run_in_container = build_step_runner(ContainerSpawner(FakeHabitatRuntime(), HostSpawner()))
    step = python_step("import sys; print('boom', file=sys.stderr); sys.exit(1)")
    outcome = await run_in_container(step, ".", ContainerPlace("c1", "/work/repo"))
    assert outcome == StepFailed("boom\n", 1)


async def test_a_step_in_a_container_writing_to_both_streams_reports_both() -> None:
    run_in_container = build_step_runner(ContainerSpawner(FakeHabitatRuntime(), HostSpawner()))
    step = python_step("import sys; print('out'); print('err', file=sys.stderr); sys.exit(1)")
    outcome = await run_in_container(step, ".", ContainerPlace("c1", "/work/repo"))
    assert outcome == StepFailed("out\nerr\n", 1)
