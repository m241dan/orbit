"""Rebuilding a workspace's habitat as landings change its inputs: after a landing that moved
the base and changed a path that could be an input, the inputs' blob ids at the new base are
compared with those the habitat was proven from, or, for one not running on those (broken,
never built or mid-build), with those before the landing, and any difference marks it stale,
saved and published, and starts a rebuild, queued behind a build that runs already. The record
keeps its proven digests until the rebuild is proven, and a landing never waits for the
build."""

from collections.abc import Mapping
from dataclasses import dataclass

from orbit.agent.application.habitat_builder import HabitatBuilder
from orbit.agent.application.habitat_detection import HabitatDetection, read_habitat_inputs
from orbit.agent.application.ports import CoderTree, StoreFailed, TreeFailed
from orbit.agent.domain.habitat_inputs import (
    can_change_habitat_inputs,
    choose_input_baseline,
    find_stale_inputs,
)
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import (
    HabitatRecord,
    LandingChange,
    StartRebuild,
    choose_rebuild,
    refuse_habitat_change,
    word_rebuild_reason,
)
from orbit.tracing import current_span


@dataclass(frozen=True)
class RebuildParts:
    """What rebuilding a habitat uses: the ``detection`` owning its record, the ``builder``
    that builds it, the ``tree`` landings move the base of, and the project's ``[habitat]``
    table, ``config``."""

    detection: HabitatDetection
    builder: HabitatBuilder
    tree: CoderTree
    config: HabitatConfig | None


class HabitatRebuilds:
    """Marks the workspace's habitat stale and rebuilds it as landings change its inputs, from
    the parts in ``parts``."""

    def __init__(self, parts: RebuildParts) -> None:
        self._parts = parts

    def refuse_changes(self, change: LandingChange) -> str | None:
        """Why a coder's landing that made ``change`` is refused, as
        :func:`refuse_habitat_change` says of the habitat's record now and the Dockerfile the
        project's ``[habitat]`` table it was detected with names; none if it may merge."""
        config = self._parts.config
        configured = None if config is None else config.dockerfile
        return refuse_habitat_change(change, self._parts.detection.record, configured)

    async def read_base(self) -> str | None:
        """The base's commit before a landing; none if git can't tell, the failure recorded on
        the span current."""
        try:
            return await self._parts.tree.base_commit()
        except TreeFailed as exc:
            current_span().error(f"The habitat's inputs couldn't be checked: {exc}", exc)
            return None

    async def check(self, before: str | None) -> None:
        """Mark the habitat stale and rebuild it if the landing that moved the base from
        ``before``, if known, changed its inputs. A tree or store that fails changes nothing,
        the failure recorded on the span current."""
        record = self._parts.detection.record
        if before is None or record is None or record.dockerfile_path is None:
            return
        try:
            await self._check(record.dockerfile_path, before)
        except (TreeFailed, StoreFailed) as exc:
            current_span().error(f"The habitat's inputs couldn't be checked: {exc}", exc)

    async def _check(self, dockerfile_path: str, before: str) -> None:
        """Mark the habitat built from ``dockerfile_path`` stale and rebuild it if the base
        moved since ``before`` and its inputs changed; the inputs are listed only when a path
        the landing changed could be one. Raises :class:`TreeFailed` or
        :class:`StoreFailed` when the tree or store fails."""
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
        """The inputs, as :func:`find_stale_inputs` gives them, that make ``record``'s habitat,
        built from ``dockerfile_path``, stale once the base moved from ``before`` to ``after``.
        Raises :class:`TreeFailed` when git fails."""
        current = await self._read_inputs(dockerfile_path, after)
        previous = (
            await self._read_inputs(dockerfile_path, before)
            if choose_input_baseline(record) == "landing"
            else {}
        )
        return find_stale_inputs(record, previous, current)

    async def _read_inputs(self, dockerfile_path: str, commit: str) -> Mapping[str, str]:
        """The inputs of the habitat built from ``dockerfile_path`` at ``commit``, by path,
        their blob ids. Raises :class:`TreeFailed` when git fails."""
        return await read_habitat_inputs(
            self._parts.tree, commit, dockerfile_path, self._parts.config
        )

    async def _start_rebuild(self, record: HabitatRecord, reason: str) -> None:
        """Mark ``record`` stale and build it for ``reason``, unless the builder builds
        already, when it's only queued behind the one that runs. Raises :class:`StoreFailed`
        when it can't be saved."""
        builder = self._parts.builder
        step = choose_rebuild(record, builder.activity)
        if isinstance(step, StartRebuild):
            await self._parts.detection.change(step.record)
        builder.start(reason)
