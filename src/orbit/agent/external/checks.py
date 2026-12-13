"""Verification steps as processes: how to run one."""

import asyncio
import os
import signal

from orbit.agent.application.ports import (
    Place,
    Spawner,
    SpawnOptions,
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    StepRunner,
)
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.processes import start_failure

# Steps' output is quoted to agents, so colour codes are noise: NO_COLOR (no-color.org) asks
# tools to leave them out.
STEP_ENV = {"NO_COLOR": "1"}


def build_step_runner(spawner: Spawner) -> StepRunner:
    """The step runner starting each step through ``spawner``, in the place it's given."""

    async def run_step(step: VerificationStep, root: str, place: Place) -> StepOutcome:
        """Run ``step`` in ``root`` in ``place``; returns how it came out with its combined
        stdout and stderr, or a line saying so when it failed without any: killed when SIGKILL
        ended it, whoever sent it. Whatever the step started is stopped when it ends, what left
        its process group too."""
        try:
            returncode, output = await _run(spawner, step, root, place)
        except OSError as error:
            return StepFailed(start_failure(step.command, root, error))
        return _classify(returncode, output.decode(errors="replace"))

    return run_step


async def _run(
    spawner: Spawner, step: VerificationStep, root: str, place: Place
) -> tuple[int, bytes]:
    """``step``'s exit status and combined output, run through ``spawner`` in ``root`` in
    ``place`` with no input.

    Raises ``OSError`` when it can't start.
    """
    options = SpawnOptions(
        cwd=root,
        env={**os.environ, **STEP_ENV},
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    async with spawner.spawn(step.command, place, options) as process:
        output, _ = await process.communicate()
    assert process.returncode is not None
    return process.returncode, output


def _classify(returncode: int, text: str) -> StepOutcome:
    """How a step that exited with ``returncode``, printing ``text``, came out."""
    if returncode == 0:
        return StepPassed(text)
    shown = text if text.strip() else f"No output; exit status {returncode}."
    return StepKilled(shown) if returncode == -signal.SIGKILL else StepFailed(shown)
