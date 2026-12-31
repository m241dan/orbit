import asyncio

from orbit.agent.application.ports import ContainerPlace, Spawner, SpawnOptions, StepRunner
from orbit.agent.domain.command_endings import build_redirected_command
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
    async def run_step(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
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
    options = SpawnOptions(
        cwd=root,
        env=dict(STEP_ENV),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    command = (
        step.command
        if place.output_file is None
        else build_redirected_command(step.command, place.output_file)
    )
    async with spawner.spawn(command, place, options) as process:
        output, errors = await process.communicate()
    assert process.returncode is not None
    return process.returncode, output + (errors or b"")
