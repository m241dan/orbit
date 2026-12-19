"""A workspace's work lane as a side of its pairs sees it: where its paired tasks' verified work
parks until their pairs pass their integration checks, the place each side takes in a check's
pod, and the fixes and landings its pairs ask of it."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.integration_pod import PodSide
from orbit.agent.application.pair_landings import IntegrationRefused
from orbit.agent.application.ports import CoderTree, StepRunner, TreeFailed, WriteContract
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.domain.habitat_proofs import ProofMounts, StepRun
from orbit.agent.domain.pair_integration import Rebase, build_pod_spec, word_no_pod_side
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.step_images import DigestSteps
from orbit.protocol import CODER


@dataclass(frozen=True)
class PodParts:
    """What a workspace's side takes its place in an integration pod with: its ``tree``, whose
    copies check its parked work out, the ``images`` its steps run from, its ``seat`` at the
    check slots, what writes a contract's files and gives their directory
    (``write_contract``), and the ``run_step`` that runs a step in a container."""

    tree: CoderTree
    images: StepImages
    seat: CheckSeat
    write_contract: WriteContract
    run_step: StepRunner


class PairParking:
    """The work ``lane`` of the workspace ``workspace_id`` as a side of its pairs, taking its
    place in their pods with ``parts``, if it can, and running its coder's lane with ``kick``
    as it's given a fix."""

    def __init__(
        self,
        workspace_id: str,
        lane: WorkLane,
        parts: PodParts | None,
        kick: Callable[[str], None],
    ) -> None:
        self._workspace_id = workspace_id
        self._lane = lane
        self._parts = parts
        self._kick = kick

    def is_parked(self, task_id: str) -> bool:
        """Whether task ``task_id``'s work is parked."""
        return self._lane.is_parked(task_id)

    @asynccontextmanager
    async def enter_pod_side(self, task_id: str, contract: Contract) -> AsyncIterator[PodSide]:
        """Task ``task_id``'s place in its pair's pod, bound by ``contract``, for the block: its
        check slot and container's memory held, and its slice's digest, its parked work, or the
        base once it landed, copied out of the tree and dropped after it. Raises
        :class:`IntegrationRefused` when the workspace runs no steps in containers, its habitat
        isn't proven, or the contract's files or the copy can't be made."""
        parts = self._parts
        image = None if parts is None else parts.images.choose_image()
        site = None if parts is None else parts.images.site
        if parts is None or site is None or not isinstance(image, DigestSteps):
            raise IntegrationRefused(self._workspace_id, word_no_pod_side(self._workspace_id))
        with parts.images.hold_image(image):
            async with parts.seat.hold(task_id), self._enter_copy(parts, task_id, contract) as made:
                yield self._place(parts, site, image, made)

    @asynccontextmanager
    async def _enter_copy(
        self, parts: PodParts, task_id: str, contract: Contract
    ) -> AsyncIterator[tuple[str, str]]:
        """A copy of task ``task_id``'s parked work, or of the base once it landed, and the
        directory of ``contract``'s files, for the block, the copy dropped after it. Raises
        :class:`IntegrationRefused` when either can't be made."""
        tree = parts.tree
        try:
            directory = await parts.write_contract(contract)
            commit = self._lane.find_parked_tip(task_id) or await tree.base_commit()
            checkout = await tree.copy(commit)
        except TreeFailed as error:  # A contract's files failing too.
            raise IntegrationRefused(self._workspace_id, str(error)) from error
        try:
            yield checkout, directory
        finally:
            await tree.drop_copy(checkout)

    def _place(
        self, parts: PodParts, site: ContainerSite, image: DigestSteps, made: tuple[str, str]
    ) -> PodSide:
        """The side's place in the pod, its container from ``image``'s digest at ``site``, the
        copy and contract directory ``made`` mounted."""
        checkout, directory = made
        run = StepRun(
            self._workspace_id, site.run.orbit_id, site.run.memory, test_access=site.test_access
        )
        mounts = ProofMounts(checkout, site.mirror, "overlay")
        spec = build_pod_spec(run, image.digest, mounts, directory, image.binds)
        return PodSide(self._workspace_id, site.run.runtime, spec, checkout, parts.run_step)

    async def rebase(self, task_id: str) -> Rebase:
        """Move task ``task_id``'s parked work onto the base if it moved."""
        return await self._lane.rebase_parked(task_id)

    async def land(self, task_id: str) -> str | None:
        """Land task ``task_id``'s parked work; returns why it didn't."""
        return await self._lane.land_parked(task_id)

    async def queue_fix(self, task_id: str, prompt: str) -> None:
        """Queue a fix of task ``task_id``'s parked work, and run the coder's lane if it starts
        by itself."""
        await self._lane.queue_pair_fix(task_id, prompt)
        self._kick(CODER)
