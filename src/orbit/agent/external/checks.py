"""Verification steps as processes: how to run one."""

import asyncio
import os

from orbit.agent.application.ports import (
    HostPlace,
    Place,
    Spawner,
    SpawnOptions,
    StepRunner,
)
from orbit.agent.domain.verification import (
    StepFailed,
    StepOutcome,
    VerificationStep,
    classify_step_exit,
)
from orbit.agent.external.processes import start_failure

# Steps' output is quoted to agents, so colour codes are noise: NO_COLOR (no-color.org) asks
# tools to leave them out.
STEP_ENV = {"NO_COLOR": "1"}


def choose_step_env(place: Place) -> dict[str, str]:
    """The environment a step runs with in ``place``: Orbit's own with colour turned off on the
    host; only colour turned off in a container, beside the image's own environment."""
    return {**os.environ, **STEP_ENV} if isinstance(place, HostPlace) else dict(STEP_ENV)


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
        return classify_step_exit(returncode, output.decode(errors="replace"))

    return run_step


async def _run(
    spawner: Spawner, step: VerificationStep, root: str, place: Place
) -> tuple[int, bytes]:
    """``step``'s exit status and combined output, run through ``spawner`` in ``root`` in
    ``place`` with no input: its streams interleaved where the spawner merges them, as the host
    does, else its stdout followed by its stderr.

    Raises ``OSError`` when it can't start.
    """
    options = SpawnOptions(
        cwd=root,
        env=choose_step_env(place),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    async with spawner.spawn(step.command, place, options) as process:
        output, errors = await process.communicate()
    assert process.returncode is not None
    return process.returncode, output + (errors or b"")
