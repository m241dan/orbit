"""Verification steps as processes: how to run one."""

import os
import signal

from orbit.agent.application.ports import StepFailed, StepKilled, StepOutcome, StepPassed
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.processes import Reach, run_process, start_failure

# Steps' output is quoted to agents, so colour codes are noise: NO_COLOR (no-color.org) asks
# tools to leave them out.
STEP_ENV = {"NO_COLOR": "1"}


async def run_step(step: VerificationStep, root: str) -> StepOutcome:
    """Run ``step`` in ``root``; returns how it came out with its combined stdout and stderr,
    or a line saying so when it failed without any: killed when SIGKILL ended it, whoever sent
    it. Whatever the step started is stopped when it ends, what left its process group too."""
    try:
        returncode, output = await run_process(
            step.command, root, env={**os.environ, **STEP_ENV}, reach=Reach.EVERYTHING_STARTED
        )
    except OSError as error:
        return StepFailed(start_failure(step.command, root, error))
    text = output.decode(errors="replace")
    if returncode == 0:
        return StepPassed(text)
    shown = text if text.strip() else f"No output; exit status {returncode}."
    return StepKilled(shown) if returncode == -signal.SIGKILL else StepFailed(shown)
