"""Detecting a workspace's habitat as it opens: finding its Dockerfile at the base commit,
keeping the record saved when it still holds, and telling the frontends when it changes."""

import asyncio
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field

from orbit.agent.application.ports import CoderTree, Publish, SessionStore, StoreFailed, TreeFailed
from orbit.agent.domain.habitat_inputs import find_habitat_inputs
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import HabitatRecord, detect_habitat, show_habitat
from orbit.agent.domain.run_images import DetectionPhase
from orbit.protocol import HabitatAwaiting, HabitatChanged
from orbit.tracing import AttributeKey, NoTelemetry, Span, SpanName, Telemetry, no_span


async def read_habitat_inputs(
    tree: CoderTree, commit: str, dockerfile_path: str | None, config: HabitatConfig | None
) -> dict[str, str]:
    """The inputs, at ``commit`` in ``tree``, of the habitat built from ``dockerfile_path``
    with the project's ``[habitat]`` table, ``config``: by path, their blob ids, from one
    listing of the tree. Raises :class:`TreeFailed` when git fails."""
    blob_ids = await tree.read_blob_ids(commit)
    inputs = find_habitat_inputs(blob_ids.keys(), dockerfile_path, config, tree.setup)
    return {path: blob_ids[path] for path in inputs}


@dataclass(frozen=True)
class DetectionParts:
    """What detecting a habitat uses: the ``workspace_id`` it's of, the project's
    ``[habitat]`` table, ``config``, the ``tree`` whose base commit it looks in (none outside a
    git repository), the ``store`` its record is saved in, if any, what ``publish``\\es its
    changes, and the ``telemetry`` the detection is traced with."""

    workspace_id: str
    config: HabitatConfig | None
    tree: CoderTree | None
    store: SessionStore | None
    publish: Publish
    telemetry: Telemetry = field(default_factory=NoTelemetry)


def _show_none(_: HabitatRecord) -> HabitatAwaiting | None:
    """No proposal awaiting the owner's confirmation, whatever the habitat's record."""
    return None


async def _watch_nothing(_: HabitatRecord) -> None:
    """Act on no change of the habitat's record."""


class HabitatDetection:
    """The workspace's habitat, as detected from the parts in ``parts``: it owns the record
    current, the one saved until a detection replaces it, and tells :attr:`watch` of each record
    it publishes."""

    def __init__(self, parts: DetectionParts) -> None:
        self._parts = parts
        self._record: HabitatRecord | None = None
        self._phase = DetectionPhase.NOT_STARTED
        # Set as the phase becomes detected, waking the waits for the first detection.
        self._detected = asyncio.Event()
        # How the proposal awaiting the owner, if any, is shown beside a record.
        self.awaiting: Callable[[HabitatRecord], HabitatAwaiting | None] = _show_none
        # What acts on each record published, such as the work lane's wait for the habitat.
        self.watch: Callable[[HabitatRecord], Awaitable[None]] = _watch_nothing

    @property
    def record(self) -> HabitatRecord | None:
        """The workspace's habitat record; none until one is read or detected."""
        return self._record

    @property
    def phase(self) -> DetectionPhase:
        """How far the first detection has got."""
        return self._phase

    def start(self) -> bool:
        """Mark the first detection as started, unless it has started or ended already; whether
        it was marked."""
        if self._phase is not DetectionPhase.NOT_STARTED:
            return False
        self._phase = DetectionPhase.DETECTING
        return True

    async def change(self, record: HabitatRecord) -> None:
        """Make ``record`` the workspace's habitat, saving it and publishing it. Raises
        :class:`StoreFailed` when it can't be saved, leaving the record as it was."""
        if self._parts.store is not None:
            await self._parts.store.save_habitat(record)
        await self.show(record)

    async def show(self, record: HabitatRecord) -> None:
        """Make ``record`` the workspace's habitat and publish it, without saving it, as when
        its store fails: it holds until the next change, or until orbit opens the workspace
        again."""
        self._record = record
        await self._parts.publish(show_habitat(record, self.awaiting(record)))
        await self.watch(record)

    @property
    def current(self) -> HabitatChanged | None:
        """The workspace's habitat as frontends are sent it; none until one is read or
        detected."""
        record = self._record
        return None if record is None else show_habitat(record, self.awaiting(record))

    async def detect(self) -> None:
        """Detect the habitat in a span of its own, saving the record and publishing it if it
        changed. A tree or store that fails leaves the record as it was, the failure recorded
        on the span."""
        parts = self._parts
        attributes = {AttributeKey.WORKSPACE_ID: parts.workspace_id}
        with no_span(), parts.telemetry.span(SpanName.HABITAT_DETECTION, attributes) as span:
            try:
                await self._detect(span)
            except (TreeFailed, StoreFailed) as exc:
                span.error(f"The habitat couldn't be detected: {exc}", exc)
            finally:
                self._end()

    async def wait_detected(self) -> None:
        """Wait until the first detection has ended, however it ended, so the record it read or
        detected, if any, is held, or until :meth:`stop_waiting` is called."""
        await self._detected.wait()

    def stop_waiting(self) -> None:
        """End the waits for the first detection, as what would run it has stopped, whether it
        ran or not."""
        self._end()

    def _end(self) -> None:
        """Mark the first detection as detected, waking the waits for it."""
        self._phase = DetectionPhase.DETECTED
        self._detected.set()

    async def _detect(self, span: Span) -> None:
        """Detect the habitat, recording on ``span`` what it found and whether it changed.
        Raises :class:`TreeFailed` or :class:`StoreFailed` when the tree or store fails."""
        parts = self._parts
        stored = await parts.store.load_habitat() if parts.store is not None else None
        self._record = stored
        files = await self._read_tracked_files()
        record = detect_habitat(parts.workspace_id, parts.config, files, stored)
        changed = record != stored
        span.set_attributes(
            {
                AttributeKey.HABITAT_SOURCE: record.source,
                AttributeKey.HABITAT_STATE: record.state,
                AttributeKey.HABITAT_CHANGED: changed,
            }
        )
        if changed:
            await self.change(record)

    async def _read_tracked_files(self) -> Collection[str]:
        """The files tracked at the base commit; none without a tree. Raises
        :class:`TreeFailed` when git fails."""
        tree = self._parts.tree
        if tree is None:
            return ()
        return await tree.tracked_files(await tree.base_commit())
