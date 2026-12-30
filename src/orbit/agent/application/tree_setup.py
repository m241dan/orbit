from dataclasses import dataclass

from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.container_steps import StepImages
from orbit.agent.application.ports import Publish, RunStep, SetupRunners, StepRunner
from orbit.agent.application.verifier import convert_to_failure, first_failure, retry_kills
from orbit.agent.domain.checks import Setup, setup_step
from orbit.agent.domain.memory import choose_work_rank
from orbit.agent.domain.step_images import StepImage
from orbit.agent.domain.verification import trim_output


@dataclass(frozen=True)
class SetupSite:
    images: StepImages
    run_step: StepRunner
    seat: CheckSeat
    publish: Publish


def make_setup_runners(site: SetupSite) -> SetupRunners:
    """The setups run at ``site``: the coder's checkout's holding a check slot and running again if
    the system kills it, a copy's holding none, as whoever makes the copy holds one."""

    async def run_for_tree(setup: Setup, path: str) -> str | None:
        async with site.seat.hold(choose_work_rank("tree_setup")):
            image = await site.images.choose_work_image(path)
            return await _run_setup(site, setup, path, image, retried=True)

    async def run_for_copy(setup: Setup, path: str) -> str | None:
        return await _run_setup(site, setup, path, site.images.choose_image(), retried=False)

    return SetupRunners(run_for_tree, run_for_copy)


async def _run_setup(
    site: SetupSite, setup: Setup, path: str, image: StepImage, *, retried: bool
) -> str | None:
    with site.images.hold_image(image):
        once = site.images.make_runner(site.run_step, image, "writable")
        runner: RunStep = retry_kills(once, site.seat.alone, site.publish) if retried else once
        found = await first_failure((setup_step(setup),), runner, path)
    failure = convert_to_failure(found)
    return None if failure is None else trim_output(failure.reason)
