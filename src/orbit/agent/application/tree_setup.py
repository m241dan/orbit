"""Running a project's setup in the coder's checkout and in copies of it: as the step ``setup``,
in a fresh container from the habitat's slice with the tree mounted writable, as the habitat's
proof and the named sets run theirs, so what it installs is there for the agent and the checks."""

from dataclasses import dataclass

from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.container_steps import StepImages
from orbit.agent.application.ports import Publish, RunStep, SetupRunners, StepRunner
from orbit.agent.application.verifier import convert_to_failure, first_failure, retry_kills
from orbit.agent.domain.checks import Setup, setup_step
from orbit.agent.domain.verification import trim_output


@dataclass(frozen=True)
class SetupSite:
    """Where a workspace's trees are set up: where ``images`` say its steps run, through
    ``run_step``, holding a check run's slot at ``seat``, and its container's memory there, and
    noting with ``publish`` a setup the system killed as it runs again."""

    images: StepImages
    run_step: StepRunner
    seat: CheckSeat
    publish: Publish


def make_setup_runners(site: SetupSite) -> SetupRunners:
    """How setups run at ``site``: the coder's checkout's holding a slot at the seat, running
    again if the system kills it; a copy's holding none, as whoever makes the copy holds one."""

    async def run_for_tree(setup: Setup, path: str) -> str | None:
        async with site.seat.hold():
            return await _run_setup(site, setup, path, retried=True)

    async def run_for_copy(setup: Setup, path: str) -> str | None:
        return await _run_setup(site, setup, path, retried=False)

    return SetupRunners(run_for_tree, run_for_copy)


async def _run_setup(site: SetupSite, setup: Setup, path: str, *, retried: bool) -> str | None:
    """Run ``setup`` in the tree at ``path`` at ``site``, its image held meanwhile, again if
    it's killed when it's ``retried``; returns why it failed, none once it's done."""
    image = site.images.choose_image()
    with site.images.hold_image(image):
        once = site.images.make_runner(site.run_step, image, "writable")
        runner: RunStep = retry_kills(once, site.seat.alone, site.publish) if retried else once
        found = await first_failure((setup_step(setup),), runner, path)
    failure = convert_to_failure(found)
    return None if failure is None else trim_output(failure[1])
