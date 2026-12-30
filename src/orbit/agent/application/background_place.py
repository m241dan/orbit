from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from functools import partial

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.container_steps import (
    AddedVariables,
    CheckoutSteps,
    RunEnv,
    SetUpCheckout,
    SetupUnpassed,
    SetUpWork,
    StepImages,
)
from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import (
    CoderTree,
    RoundEnd,
    RoundRequest,
    RoundStart,
    RunStep,
    StepRunner,
    TreeFailed,
)
from orbit.agent.application.verifier import run_to_first_unpassed
from orbit.agent.domain.background_tests import (
    ROUND_OVERTIME,
    find_round_variables,
    judge_round,
    name_background_agent,
)
from orbit.agent.domain.checker_agents import name_kept_directory
from orbit.agent.domain.containers import MountMode
from orbit.agent.domain.memory import Memory, MemoryHolding
from orbit.agent.domain.step_images import StepImage
from orbit.agent.domain.verification import StepOutcome
from orbit.execution.racing import Finished, run_unless
from orbit.execution.sleeping import Sleep

_ROUND = MemoryHolding("last", "round", "lends_nothing")


@dataclass(frozen=True)
class MachinePlace:
    """The place that runs background rounds on this machine, in containers from the proven
    habitat image, holding their memory from ``containers`` as a round's, at the ``last`` rank,
    within ``limit``, and no check slot; ``sleep`` times a round's overtime, and ``trace_steps``
    wraps each runner of a round's steps as the round's span is current."""

    tree: CoderTree
    run_step: StepRunner
    images: StepImages
    containers: Callable[[], ContainerMemory]
    limit: Memory | None
    clock: Clock
    sleep: Sleep
    trace_steps: Callable[[RunStep], RunStep]

    async def run(self, request: RoundRequest, started: Callable[[RoundStart], None]) -> RoundEnd:
        """Run a round as :data:`~orbit.agent.application.ports.RunRound` says."""
        agent = name_background_agent(request.set_name)
        held = self.containers().hold(request.workspace_id, agent, None, self.limit, _ROUND)
        async with held:
            try:
                commit = await self.tree.base_commit()
            except TreeFailed as exc:
                return RoundEnd("broken", None, str(exc))
            started(RoundStart(commit, self.clock()))
            raced = await run_unless(
                self._run_held(request, commit), self._wait_out(request.length + ROUND_OVERTIME)
            )
            return raced.result if isinstance(raced, Finished) else RoundEnd("overtime", commit)

    async def _wait_out(self, length: timedelta) -> None:
        await self.sleep(length)

    async def _run_held(self, request: RoundRequest, commit: str) -> RoundEnd:
        image = self.images.choose_image()
        with self.images.hold_image(image):
            try:
                return await self._run_round(request, commit, image)
            except TreeFailed as exc:
                return RoundEnd("broken", commit, str(exc))

    async def _run_round(self, request: RoundRequest, commit: str, image: StepImage) -> RoundEnd:
        name = request.set_name
        checkout = SetUpCheckout(
            image, commit, name_background_agent(name), name_kept_directory(name), self.tree.setup
        )
        work = SetUpWork(partial(self._make_runner, request), partial(_run_steps, request))
        ran = await self.images.run_set_up(checkout, work)
        judgement = (
            judge_round((ran.outcome,), "first_is_setup")
            if isinstance(ran, SetupUnpassed)
            else judge_round(ran, "no_setup")
        )
        return RoundEnd(judgement.ending, commit, judgement.reason)

    def _make_runner(
        self, request: RoundRequest, image: StepImage, mode: MountMode, env: RunEnv
    ) -> RunStep:
        added = AddedVariables(others=find_round_variables(request.length))
        return self.trace_steps(self.images.make_runner(self.run_step, image, mode, env, added))


async def _run_steps(request: RoundRequest, steps: CheckoutSteps) -> tuple[StepOutcome, ...]:
    return await run_to_first_unpassed(request.steps, steps.make_runner(steps.image), steps.root)
