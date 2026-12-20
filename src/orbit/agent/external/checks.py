"""Verification steps as processes: how to run one."""

import asyncio

from orbit.agent.application.ports import ContainerPlace, Spawner, SpawnOptions, StepRunner
from orbit.agent.domain.inherited_env import STEP_ENV
from orbit.agent.domain.verification import (
    StepFailed,
    StepOutcome,
    VerificationStep,
    classify_step_exit,
)
from orbit.agent.external.processes import (
    classify_start_failure,
    find_unstarted_program,
    word_start_failure,
)


def build_step_runner(spawner: Spawner) -> StepRunner:
    """The step runner starting each step through ``spawner``, in the container it's given."""

    async def run_step(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        """Run ``step`` in ``root`` in ``place``; returns how it came out with its combined
        stdout and stderr, or a line saying so when it failed without any: killed when SIGKILL
        ended it, whoever sent it. Whatever the step started is stopped when it ends, what left
        its process group too. A step that couldn't start for want of its program names
        it."""
        try:
            returncode, output = await _run(spawner, step, root, place)
        except OSError as error:
            failure = classify_start_failure(step.command, root, error)
            return StepFailed(
                word_start_failure(step.command, failure),
                unstarted_program=find_unstarted_program(failure),
            )
        return classify_step_exit(returncode, output.decode(errors="replace"))

    return run_step


async def _run(
    spawner: Spawner, step: VerificationStep, root: str, place: ContainerPlace
) -> tuple[int, bytes]:
    """``step``'s exit status and combined output, run through ``spawner`` in ``root`` in
    ``place`` with no input: its streams interleaved where the spawner merges them, else its
    stdout followed by its stderr.

    Raises ``OSError`` when it can't start.
    """
    options = SpawnOptions(
        cwd=root,
        env=dict(STEP_ENV),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    async with spawner.spawn(step.command, place, options) as process:
        output, errors = await process.communicate()
    assert process.returncode is not None
    return process.returncode, output + (errors or b"")
