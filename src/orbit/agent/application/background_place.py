from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.container_steps import AddedVariables, RunEnv, StepImages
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
from orbit.agent.application.set_runs import KEPT_PREFIX
from orbit.agent.application.verifier import run_to_first_unpassed
from orbit.agent.domain.background_tests import (
    ROUND_OVERTIME,
    RoundSetup,
    classify_round,
    find_round_reason,
    find_round_variables,
    name_background_agent,
)
from orbit.agent.domain.checks import Setup, setup_step
from orbit.agent.domain.containers import MountMode
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.step_images import StepImage
from orbit.agent.domain.verification import StepOutcome, StepPassed
from orbit.execution.racing import Finished, run_unless
from orbit.execution.sleeping import Sleep


@dataclass(frozen=True)
class _Round:
    request: RoundRequest
    commit: str
    image: StepImage
    env: RunEnv


@dataclass(frozen=True)
class MachinePlace:
    """The place that runs background rounds on this machine, in containers from the proven
    habitat image, holding their memory from ``containers`` at the ``last`` rank, within
    ``limit``, and no check slot; ``sleep`` times a round's overtime."""

    tree: CoderTree
    run_step: StepRunner
    images: StepImages
    containers: Callable[[], ContainerMemory]
    limit: Memory | None
    clock: Clock
    sleep: Sleep

    async def run(self, request: RoundRequest, started: Callable[[RoundStart], None]) -> RoundEnd:
        """Run a round as :data:`~orbit.agent.application.ports.RunRound` says."""
        agent = name_background_agent(request.set_name)
        async with self.containers().hold(request.workspace_id, agent, None, self.limit, "last"):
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
                return await self._run_kept(request, commit, image)
            except TreeFailed as exc:
                return RoundEnd("broken", commit, str(exc))

    async def _run_kept(self, request: RoundRequest, commit: str, image: StepImage) -> RoundEnd:
        images = self.images
        kept = await images.add_kept_directory(image, f"{KEPT_PREFIX}{request.set_name}")
        each = _Round(request, commit, kept, images.make_run_env())
        checkout = images.make_checkout(kept, commit, name_background_agent(request.set_name))
        async with checkout as root:
            return await self._run_steps(each, root)

    async def _run_steps(self, each: _Round, root: str) -> RoundEnd:
        setup = self.tree.setup
        set_up = () if setup is None else await self._run_setup(each, root, setup)
        outcomes = (*set_up, *await self._run_unless_unset(each, root, set_up))
        kind: RoundSetup = "no_setup" if setup is None else "first_is_setup"
        ending = classify_round(outcomes, kind)
        reason = find_round_reason(outcomes) if ending == "broken" else ""
        return RoundEnd(ending, each.commit, reason)

    async def _run_setup(self, each: _Round, root: str, setup: Setup) -> tuple[StepOutcome, ...]:
        runner = self._make_runner(each, "writable")
        return await run_to_first_unpassed((setup_step(setup),), runner, root)

    async def _run_unless_unset(
        self, each: _Round, root: str, set_up: Sequence[StepOutcome]
    ) -> tuple[StepOutcome, ...]:
        if not all(isinstance(outcome, StepPassed) for outcome in set_up):
            return ()
        runner = self._make_runner(each, "overlay")
        return await run_to_first_unpassed(each.request.steps, runner, root)

    def _make_runner(self, each: _Round, mode: MountMode) -> RunStep:
        added = AddedVariables(others=find_round_variables(each.request.length))
        return self.images.make_runner(self.run_step, each.image, mode, each.env, added)
