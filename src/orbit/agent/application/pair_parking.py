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
    tree: CoderTree
    images: StepImages
    seat: CheckSeat
    write_contract: WriteContract
    run_step: StepRunner


class PairParking:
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
        return self._lane.is_parked(task_id)

    def find_pod_seat(self) -> CheckSeat | None:
        return None if self._parts is None else self._parts.seat

    @asynccontextmanager
    async def enter_pod_side(self, task_id: str, contract: Contract) -> AsyncIterator[PodSide]:
        """Task ``task_id``'s place in its pair's pod for the block, its image and copy of its work
        held until the block ends; the pair's check slot and memory are held before, by
        :class:`PairLandings`. Raises :class:`IntegrationRefused` when the workspace runs no steps
        in containers, its habitat isn't proven, or the contract's files or the copy can't be
        made."""
        parts = self._parts
        image = None if parts is None else parts.images.choose_image()
        site = None if parts is None else parts.images.site
        if parts is None or site is None or not isinstance(image, DigestSteps):
            raise IntegrationRefused(self._workspace_id, word_no_pod_side(self._workspace_id))
        with parts.images.hold_image(image):
            async with self._enter_copy(parts, task_id, contract) as made:
                yield self._place(parts, site, image, made)

    @asynccontextmanager
    async def _enter_copy(
        self, parts: PodParts, task_id: str, contract: Contract
    ) -> AsyncIterator[tuple[str, str]]:
        tree = parts.tree
        try:
            directory = await parts.write_contract(contract)
            commit = self._lane.find_parked_tip(task_id) or await tree.base_commit()
            checkout = await tree.copy(commit)
        except TreeFailed as error:
            raise IntegrationRefused(self._workspace_id, str(error)) from error
        try:
            yield checkout, directory
        finally:
            await tree.drop_copy(checkout)

    def _place(
        self, parts: PodParts, site: ContainerSite, image: DigestSteps, made: tuple[str, str]
    ) -> PodSide:
        checkout, directory = made
        run = StepRun(
            self._workspace_id,
            site.run.orbit_id,
            site.run.memory.pod,
            test_access=site.test_access,
            tmp_size=site.tmp_size,
        )
        mounts = ProofMounts(checkout, site.mirror, "overlay")
        spec = build_pod_spec(run, image.digest, mounts, directory, image.binds)
        return PodSide(self._workspace_id, site.run.runtime, spec, checkout, parts.run_step)

    async def rebase(self, task_id: str) -> Rebase:
        return await self._lane.rebase_parked(task_id)

    async def land(self, task_id: str) -> str | None:
        """Land task ``task_id``'s parked work, returning why it didn't, or none once it did."""
        return await self._lane.land_parked(task_id)

    async def queue_fix(self, task_id: str, prompt: str) -> None:
        await self._lane.queue_pair_fix(task_id, prompt)
        self._kick(CODER)
