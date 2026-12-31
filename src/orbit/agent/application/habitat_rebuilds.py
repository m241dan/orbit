from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from orbit.agent.application.habitat_builder import HabitatBuilder
from orbit.agent.application.habitat_detection import HabitatDetection, read_habitat_inputs
from orbit.agent.application.landing import LandingRead
from orbit.agent.application.ports import CoderTree, StoreFailed, TreeFailed
from orbit.agent.application.recipe_landings import RecipeLandings
from orbit.agent.domain.habitat_inputs import (
    can_change_habitat_inputs,
    choose_input_baseline,
    find_stale_inputs,
)
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitat_waits import HabitatNeed
from orbit.agent.domain.habitats import (
    HabitatRecord,
    LandingChange,
    can_start_rebuild,
    mark_stale,
    refuse_habitat_change,
    word_rebuild_reason,
)
from orbit.tracing import current_span


@dataclass(frozen=True)
class RebuildParts:
    detection: HabitatDetection
    builder: HabitatBuilder
    tree: CoderTree
    config: HabitatConfig | None
    recipes: RecipeLandings | None = field(kw_only=True)


class HabitatRebuilds:
    def __init__(self, parts: RebuildParts) -> None:
        self._parts = parts

    async def refuse_changes(self, read: LandingRead, task_ids: Sequence[str]) -> str | None:
        """Why a landing of the tasks ``task_ids`` that made ``read``'s change is refused for the
        habitat; none if it may land. Raises :class:`TreeFailed` when the recipes Orbit proved
        for them can't be checked against it."""
        config = self._parts.config
        configured = None if config is None else config.dockerfile
        change, landable = await self._read_landable(read, task_ids)
        return refuse_habitat_change(change, self._parts.detection.record, configured, landable)

    async def _read_landable(
        self, read: LandingRead, task_ids: Sequence[str]
    ) -> tuple[LandingChange, frozenset[str]]:
        recipes, change = self._parts.recipes, read.habitat
        if recipes is None or read.head_commit is None:
            return change, frozenset()
        recipe, landable = await recipes.list_landable(task_ids, read.head_commit)
        return replace(change, recipe=recipe), landable

    async def find_recipe_moved(self, task_id: str, root: str) -> HabitatNeed | None:
        recipes = self._parts.recipes
        return None if recipes is None else await recipes.find_moved(task_id, root)

    async def find_first_recipe_moved(
        self, task_ids: Sequence[str], root: str
    ) -> tuple[str, HabitatNeed] | None:
        recipes = self._parts.recipes
        return None if recipes is None else await recipes.find_first_moved(task_ids, root)

    async def take_landed_recipe(self) -> None:
        if self._parts.recipes is not None:
            await self._parts.recipes.take()

    async def read_base(self) -> str | None:
        try:
            return await self._parts.tree.base_commit()
        except TreeFailed as exc:
            current_span().error(f"The habitat's inputs couldn't be checked: {exc}", exc)
            return None

    async def check(self, before: str | None) -> None:
        """Mark the habitat stale and rebuild it if the landing that moved the base from
        ``before`` changed its inputs; a tree or store that fails changes nothing, the failure
        recorded on the span current."""
        record = self._parts.detection.record
        if before is None or record is None or record.dockerfile_path is None:
            return
        try:
            await self._check(record.dockerfile_path, before)
        except (TreeFailed, StoreFailed) as exc:
            current_span().error(f"The habitat's inputs couldn't be checked: {exc}", exc)

    async def _check(self, dockerfile_path: str, before: str) -> None:
        tree = self._parts.tree
        after = await tree.base_commit()
        record = self._parts.detection.record
        if after == before or record is None:
            return
        changed = await tree.changed_files(before, after)
        if not can_change_habitat_inputs(changed, dockerfile_path, self._parts.config, tree.setup):
            return
        stale = await self._find_stale(record, dockerfile_path, before, after)
        latest = self._parts.detection.record
        if stale and latest is not None:
            await self._start_rebuild(latest, word_rebuild_reason(stale))

    async def _find_stale(
        self, record: HabitatRecord, dockerfile_path: str, before: str, after: str
    ) -> tuple[str, ...]:
        current = await self._read_inputs(dockerfile_path, after)
        previous = (
            await self._read_inputs(dockerfile_path, before)
            if choose_input_baseline(record) == "landing"
            else {}
        )
        return find_stale_inputs(record, previous, current)

    async def _read_inputs(self, dockerfile_path: str, commit: str) -> Mapping[str, str]:
        return await read_habitat_inputs(
            self._parts.tree, commit, dockerfile_path, self._parts.config
        )

    async def _start_rebuild(self, record: HabitatRecord, reason: str) -> None:
        builder = self._parts.builder
        if can_start_rebuild(builder.activity):
            await self._parts.detection.change(mark_stale(record))
        builder.start(reason)
