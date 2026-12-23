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
    """The inputs of the habitat built from ``dockerfile_path`` at ``commit``, by path, their
    blob ids. Raises :class:`TreeFailed` when git fails."""
    blob_ids = await tree.read_blob_ids(commit)
    inputs = find_habitat_inputs(blob_ids.keys(), dockerfile_path, config, tree.setup)
    return {path: blob_ids[path] for path in inputs}


@dataclass(frozen=True)
class DetectionParts:
    workspace_id: str
    config: HabitatConfig | None
    tree: CoderTree | None
    store: SessionStore
    publish: Publish
    telemetry: Telemetry = field(default_factory=NoTelemetry)


def _show_none(_: HabitatRecord) -> HabitatAwaiting | None:
    return None


async def _watch_nothing(_: HabitatRecord) -> None: ...


class HabitatDetection:
    """The owner of the workspace's habitat record, telling :attr:`watch` of each record it
    publishes."""

    def __init__(self, parts: DetectionParts) -> None:
        self._parts = parts
        self._record: HabitatRecord | None = None
        self._phase = DetectionPhase.NOT_STARTED
        self._detected = asyncio.Event()
        self.awaiting: Callable[[HabitatRecord], HabitatAwaiting | None] = _show_none
        self.watch: Callable[[HabitatRecord], Awaitable[None]] = _watch_nothing

    @property
    def record(self) -> HabitatRecord | None:
        return self._record

    @property
    def phase(self) -> DetectionPhase:
        return self._phase

    def start(self) -> bool:
        if self._phase is not DetectionPhase.NOT_STARTED:
            return False
        self._phase = DetectionPhase.DETECTING
        return True

    async def change(self, record: HabitatRecord) -> None:
        """Make ``record`` the workspace's habitat, saved and published. Raises
        :class:`StoreFailed` when it can't be saved, leaving the record as it was."""
        await self._parts.store.save_habitat(record)
        await self.show(record)

    async def show(self, record: HabitatRecord) -> None:
        """Make ``record`` the workspace's habitat and publish it unsaved; it holds until the
        next change, or until orbit opens the workspace again."""
        self._record = record
        await self._parts.publish(show_habitat(record, self.awaiting(record)))
        await self.watch(record)

    @property
    def current(self) -> HabitatChanged | None:
        record = self._record
        return None if record is None else show_habitat(record, self.awaiting(record))

    async def detect(self) -> None:
        """Detect the habitat, saving and publishing the record if it changed; a tree or store
        that fails leaves the record as it was, the failure recorded on the span."""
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
        """Wait until the first detection has ended, however it ended, or until
        :meth:`stop_waiting` is called."""
        await self._detected.wait()

    def stop_waiting(self) -> None:
        self._end()

    def _end(self) -> None:
        self._phase = DetectionPhase.DETECTED
        self._detected.set()

    async def _detect(self, span: Span) -> None:
        parts = self._parts
        stored = await parts.store.load_habitat()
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
        tree = self._parts.tree
        if tree is None:
            return ()
        return await tree.tracked_files(await tree.base_commit())
