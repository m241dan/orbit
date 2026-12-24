import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from pathlib import PurePath
from typing import Literal, Protocol

from orbit.agent.application.batch_frontend import Driver, Frontend, Unanswered, open_driver
from orbit.agent.application.batch_hub import Hub, HubHeard
from orbit.agent.application.browsing import Browsing
from orbit.agent.application.failures import log_unexpected
from orbit.agent.application.ports import BatchStore, StoreFailed
from orbit.agent.application.session_places import SessionIds, SessionPlaces
from orbit.agent.application.workspace_source import WorkspaceSource
from orbit.agent.domain.batch_file import PathFacts, list_named_paths
from orbit.agent.domain.batches import (
    Carry,
    Hold,
    RepoKey,
    SessionPlace,
    can_free_waiting,
    check_batch_path,
    check_deletable,
    choose_carry,
    choose_opening,
    end_handing_off,
    fail_start,
    find_add_failure,
    find_batch_named,
    find_batch_places,
    find_finish,
    find_repo,
    find_served,
    free_start,
    has_running_repo,
    hold_repo,
    hold_stopped,
    is_depth_lost,
    is_relaunched,
    is_waiting,
    is_work_change,
    list_added,
    list_known_paths,
    mark_cloning,
    mark_depth_changed,
    mark_failed,
    mark_running,
    mark_served,
    mark_stuck,
    mark_work_changed,
    move_repo,
    pick_carried,
    pick_ended,
    pick_freed,
    pick_live,
    pick_lost,
    pick_noted,
    pick_starts,
    pick_waiting,
    refuse_opening,
    restart_batch,
    resume_batch,
    start_batch,
    stop_batch,
    track_running,
    word_stage_message,
)
from orbit.agent.domain.clones import local_clone_source
from orbit.execution.background import Background
from orbit.execution.cancelling import stop_all
from orbit.execution.keyed_jobs import KeyedJobs
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import (
    PLANNER,
    PLANNER_LANE,
    WORK_LANE,
    AddWorkspace,
    Attach,
    AutoEnded,
    BatchChanged,
    BatchDeleted,
    BatchStopMode,
    CancelTurn,
    CommandRefused,
    ErrorOccurred,
    Event,
    EventEnvelope,
    RemoveWorkspace,
    RunTasks,
    SendMessage,
    SessionStateChanged,
    SetPlannerDepth,
    find_workspace,
)
from orbit.protocol.batches import (
    BatchSpec,
    BatchSummary,
    BatchUpdate,
    RepoProgress,
    StageSpec,
    classify_entry,
    drop_batch,
    find_batch,
    put_batch,
)
from orbit.tracing import AttributeKey, Attributes, SpanHandle, SpanName, Telemetry, no_span

RETRY_WAIT = timedelta(seconds=10)


class Batches:
    """The batches kept in ``store``, each change told with ``changed``. One is started at a
    time, as each reads the others across the store's awaits."""

    def __init__(
        self,
        store: BatchStore,
        workspaces: WorkspaceSource,
        browsing: Browsing | None,
        changed: Callable[[Event], Awaitable[None]],
    ) -> None:
        self._store = store
        self._workspaces = workspaces
        self._browsing = browsing
        self._changed = changed
        self._kept: tuple[BatchSummary, ...] | None = None
        self._running: frozenset[str] = frozenset()
        self._reading = asyncio.Lock()
        self._changing = asyncio.Lock()

    async def list_batches(self) -> tuple[BatchSummary, ...]:
        """The batches kept, in the order they were started. Raises :class:`ReadFailed` when the
        store can't read them."""
        async with self._reading:
            if self._kept is None:
                self._kept = tuple(await self._store.list_batches())
                self._running = frozenset(
                    batch.name for batch in self._kept if has_running_repo(batch)
                )
            return self._kept

    def is_any_repo_running(self) -> bool:
        """Whether a repository of a batch kept runs, as far as is known without reading the
        store: before the batches are first read, it may."""
        return self._kept is None or bool(self._running)

    async def start(
        self, spec: BatchSpec, starting: Callable[[str], Collection[str]]
    ) -> BatchUpdate | None:
        """Keep the batch ``spec`` starts, or the batch of its name updated, and return what the
        update did; ``starting`` is asked last, once the batch kept can't change.

        Raises :class:`Refused` as :func:`start_batch` does, and as ``invalid`` for a path outside
        the browsable root; and :class:`StoreFailed` when the store can't read or keep them.
        """
        facts = await self._read_facts(spec)
        async with self._changing:
            kept = await self.list_batches()
            held = await self._read_held_facts(kept, spec.name, facts)
            started = start_batch(spec, kept, {**held, **facts}, starting(spec.name))
            await self._keep(started.batch)
            return started.update

    async def update(self, name: str, change: Callable[[BatchSummary], BatchSummary]) -> None:
        """Keep the batch ``name`` as ``change`` makes it, unless it's unchanged or there's none.
        Raises :class:`StoreFailed` when the store can't read or keep it, keeping it unchanged."""
        async with self._changing:
            kept = await self.list_batches()
            batch = find_batch(kept, name)
            changed = batch if batch is None else change(batch)
            if changed != batch and changed is not None:
                await self._keep(changed)

    async def change(
        self, name: str, change: Callable[[BatchSummary], BatchSummary]
    ) -> tuple[BatchSummary, BatchSummary]:
        """The batch ``name`` as it was kept and as ``change`` makes it.

        Raises :class:`Refused`, coded ``unknown``, if there's no batch ``name``, and
        :class:`StoreFailed` when the store can't read or keep it, keeping it unchanged.
        """
        async with self._changing:
            batch = find_batch_named(await self.list_batches(), name)
            changed = change(batch)
            if changed != batch:
                await self._keep(changed)
            return batch, changed

    async def delete(self, name: str) -> BatchSummary:
        """The batch ``name`` forgotten. Raises :class:`Refused`, coded ``unknown`` if there's no
        batch ``name`` and ``busy`` while it's running, and :class:`StoreFailed` when the store
        can't read or delete it, keeping it."""
        async with self._changing:
            batch = find_batch_named(await self.list_batches(), name)
            check_deletable(batch)
            await self._store.delete_batch(name)
            self._kept = drop_batch(await self.list_batches(), name)
            self._running -= {name}
            await self._changed(BatchDeleted(name=name))
            return batch

    async def _keep(self, batch: BatchSummary) -> None:
        await self._store.save_batch(batch)
        before = await self.list_batches()
        self._kept = put_batch(before, batch)
        self._running = track_running(self._running, batch)
        await self._changed(BatchChanged(batch=batch))
        finish = find_finish(before, batch)
        if finish is not None:
            await self._changed(finish)

    async def _read_facts(self, spec: BatchSpec) -> dict[str, PathFacts]:
        paths = list_named_paths(spec)
        for path in paths:
            check_batch_path(path, absolute=PurePath(path).is_absolute())
            await self._confine(path)
        await self._confine_sources(spec, paths)
        facts = {path: await self._workspaces.read_path_facts(path) for path in paths}
        for found in facts.values():
            if found.kind == "repository":
                await self._confine(found.resolved)
        return facts

    async def _read_held_facts(
        self, kept: tuple[BatchSummary, ...], name: str, facts: dict[str, PathFacts]
    ) -> dict[str, PathFacts]:
        paths = [path for path in list_known_paths(kept, name) if path not in facts]
        return {path: await self._workspaces.read_path_facts(path) for path in paths}

    async def _confine_sources(self, spec: BatchSpec, paths: tuple[str, ...]) -> None:
        sources = (local_clone_source(entry) for entry in spec.repos if entry not in paths)
        for source in sources:
            if source is not None:
                await self._confine(source)

    async def _confine(self, path: str) -> None:
        if self._browsing is not None:
            await self._browsing.confined(path)


@dataclass(frozen=True)
class _Ended:
    workspace_id: str
    session: str
    event: AutoEnded


@dataclass(frozen=True)
class _Ready:
    workspace_id: str


@dataclass(frozen=True)
class _DepthLost:
    workspace_id: str
    session: str


@dataclass(frozen=True)
class _WorkChanged:
    workspace_id: str
    session: str
    busy: bool


@dataclass(frozen=True)
class _Check:
    pass


@dataclass(frozen=True)
class _Wake:
    pass


type _Owed = _Ended | _Ready | _DepthLost | _WorkChanged | _Check | HubHeard

type _Heard = _Owed | _Wake

type _Recovery = Literal["owed", "done"]

type _Sent = Literal["sent", "stopped", "stuck"]

type _Freeing = Literal["freed", "held"]


class BatchHosts(Protocol):
    """The workspace hosts as the batch runner asks of them directly, outside any connection.
    Disarming a session's auto wake-up lasts until its planner hears a message, and leaves its
    work running."""

    def list_open_sessions(self) -> dict[str, str]: ...

    def find_path(self, workspace_id: str) -> str | None: ...

    async def hold_auto(self, workspace_id: str, session: str) -> None: ...


@dataclass(frozen=True, kw_only=True)
class RunnerParts:
    telemetry: Telemetry
    sleep: Sleep = sleep_for


class BatchRunner:
    """Runs the running ``batches``, driving the hosts through connections from ``connect`` as a
    frontend would, so their refusals and modes apply. What it hears is handled one at a time,
    each repository is started in a task of its own, and a change the store fails to save is
    tried again after :data:`RETRY_WAIT` until it's saved."""

    def __init__(
        self,
        batches: Batches,
        connect: Callable[[], Frontend],
        workspaces: WorkspaceSource,
        hosts: BatchHosts,
        parts: RunnerParts,
    ) -> None:
        self._batches = batches
        self._connect = connect
        self._workspaces = workspaces
        self._hosts = hosts
        self._telemetry = parts.telemetry
        self._heard: asyncio.Queue[_Heard] = asyncio.Queue()
        self._loop: asyncio.Task[None] | None = None
        self._jobs: KeyedJobs[RepoKey, _Freeing] = KeyedJobs(self._end_job)
        self._places: SessionPlaces[RepoKey] = SessionPlaces()
        self._sessions = SessionIds(self._places)
        self._stage_spans: dict[RepoKey, SpanHandle] = {}
        self._unsaved_endings: dict[RepoKey, tuple[AutoEnded, ...]] = {}
        self._freed_in_flight: frozenset[RepoKey] = frozenset()
        self._carrying: dict[RepoKey, Carry] = {}
        self._unsaved_failures: dict[RepoKey, str] = {}
        self._owed: tuple[_Owed, ...] = ()
        self._recovery: _Recovery = "owed"
        self._retrying = Background(self._report_retry)
        self._sleep = parts.sleep
        self._hub = Hub(batches, connect, workspaces, self.wake, self._retry_later)

    def start(self) -> None:
        """Start running the batches; call it once."""
        with no_span():
            self._loop = asyncio.create_task(self._run())
        self.wake()

    def wake(self) -> None:
        self._heard.put_nowait(_Wake())

    def check(self) -> None:
        self._heard.put_nowait(_Check())

    def observe(self, workspace_id: str, envelope: EventEnvelope) -> None:
        """Queue what ``envelope`` means for the batches, if anything: every event of every
        workspace comes here, so what no batch drives is passed over without reading them."""
        for heard in (self._hub.hear(workspace_id, envelope), _hear_of(workspace_id, envelope)):
            if heard is not None and self._is_heeded(heard):
                self._heard.put_nowait(heard)

    def _is_heeded(self, heard: _Heard) -> bool:
        if self._recovery == "owed":
            return True
        if isinstance(heard, _Ended | _WorkChanged | _DepthLost):
            place = SessionPlace(workspace_id=heard.workspace_id, session=heard.session)
            return bool(self._places.list_at(place))
        return not isinstance(heard, _Check) or self._batches.is_any_repo_running()

    def list_starting(self, name: str) -> frozenset[str]:
        return frozenset(key.entry for key in self._jobs.running_keys if key.batch == name)

    async def stop(self, name: str, mode: BatchStopMode) -> None:
        """Stop the batch ``name`` and disarm its running repositories' auto wake-ups until their
        planners hear a message; with ``mode`` ``now``, cancel their work and the hub's run too.

        Raises :class:`Refused`, coded ``unknown``, if there's no batch ``name``, and
        :class:`StoreFailed` when the store can't keep it.
        """
        _, batch = await self._batches.change(name, stop_batch)
        for place in self._list_sessions(batch):
            await self._hosts.hold_auto(place.workspace_id, place.session)
            if mode == "now":
                await self._cancel(place.workspace_id, place.session)
        if mode == "now":
            await self._hub.cancel(name)

    async def resume(self, name: str) -> None:
        """Resume the batch ``name`` and have its running repositories' batch sessions carry on;
        nothing more for a batch running already.

        Raises :class:`Refused`, coded ``unknown``, if there's no batch ``name``, and
        :class:`StoreFailed` when the store can't keep it.
        """
        before, batch = await self._batches.change(name, partial(self._resume_kept, name))
        if before == batch:
            return
        for progress in pick_carried(batch):
            self._carry_on(batch, progress, "resume")
        self.wake()

    def _resume_kept(self, name: str, batch: BatchSummary) -> BatchSummary:
        return resume_batch(batch, starting=self.list_starting(name))

    async def delete(self, name: str) -> None:
        """Delete the batch ``name``, keeping its sessions, then stop serving each workspace it
        added, skipping those that's refused for. Raises as :meth:`Batches.delete` does."""
        batch = await self._batches.delete(name)
        self._forget_batch(name)
        self._hub.forget(name)
        added = list_added(batch)
        if not added:
            return
        async with open_driver(self._connect) as driver:
            for workspace_id in added:
                await driver.ask(RemoveWorkspace(workspace=workspace_id))

    def _list_sessions(self, batch: BatchSummary) -> list[SessionPlace]:
        keys = (
            (progress, RepoKey(batch=batch.name, entry=progress.repo)) for progress in batch.repos
        )
        return [
            SessionPlace(workspace_id=progress.workspace_id, session=self._sessions[key])
            for progress, key in keys
            if progress.state == "running"
            and progress.workspace_id is not None
            and key in self._sessions
        ]

    async def _cancel(self, workspace_id: str, session: str) -> None:
        async with open_driver(self._connect) as driver:
            await driver.ask(Attach(workspace=workspace_id, session=session))
            await driver.ask(CancelTurn(lane=WORK_LANE))
            await driver.ask(CancelTurn(lane=PLANNER_LANE))

    def _forget_batch(self, name: str) -> None:
        for key in _list_keys(self._stage_spans, name):
            self._end_span(key, "deleted")
        for key in _list_keys(self._places, name):
            self._places.pop(key)
        for noted in (
            self._unsaved_endings,
            self._carrying,
            self._unsaved_failures,
        ):
            for key in _list_keys(noted, name):
                del noted[key]

    async def close(self) -> None:
        loop = () if self._loop is None else (self._loop,)
        await stop_all(loop)
        await self._jobs.close()
        await self._hub.close()
        await self._retrying.close()
        for span in self._stage_spans.values():
            span.end()
        self._stage_spans.clear()

    async def _run(self) -> None:
        """Handle what's heard, one at a time. A repository freed while its start was in flight is
        started again before the frees left unsaved are retried, so being started again wins."""
        while True:
            self._owed = _note_owed(self._owed, await self._heard.get())
            if await self._recover_owed() == "owed":
                continue
            try:
                await self._hear_owed()
                await self._retry_freed()
                await self._free_unfreed()
                await self._end_noted()
                await self._fill()
            except StoreFailed as exc:
                log_unexpected("Couldn't move the batches on", exc)
                self._retry_later()

    async def _recover_owed(self) -> _Recovery:
        if self._recovery == "done":
            return "done"
        try:
            await self._recover()
        except (StoreFailed, Unanswered) as exc:
            log_unexpected("Couldn't carry the batches on", exc)
            self._retry_later()
            self._recovery = "owed" if isinstance(exc, StoreFailed) else "done"
            return self._recovery
        self._recovery = "done"
        return "done"

    async def _hear_owed(self) -> None:
        while self._owed:
            await self._hear(self._owed[0])
            self._owed = self._owed[1:]

    def _retry_later(self) -> None:
        self._retrying.start(self._wake_after())

    async def _wake_after(self) -> None:
        await self._sleep(RETRY_WAIT)
        self.wake()

    async def _report_retry(self, exc: Exception) -> None:
        log_unexpected("Couldn't wait to move the batches on", exc)

    async def _free_unfreed(self) -> None:
        for key, reason in tuple(self._unsaved_failures.items()):
            if self._jobs.is_running(key):
                continue
            del self._unsaved_failures[key]
            await self._free(key, reason)

    async def _recover(self) -> None:
        for batch in await self._batches.list_batches():
            await self._batches.update(batch.name, restart_batch)
        batches = await self._batches.list_batches()
        for batch in batches:
            for progress in pick_carried(batch):
                self._carry_on(batch, progress, "run")
        await self._note_sessions(batches)

    async def _note_sessions(self, batches: tuple[BatchSummary, ...]) -> None:
        if not any(pick_noted(batch) for batch in batches):
            return
        async with open_driver(self._connect) as driver:
            for key, place in find_batch_places(batches, driver.catalog.workspaces).items():
                self._places.put(key, place)

    async def _hear(self, heard: _Owed) -> None:
        if isinstance(heard, HubHeard):
            await self._hub.settle(heard)
        elif isinstance(heard, _Ended):
            await self._note_ending(heard)
        elif isinstance(heard, _DepthLost):
            await self._mark_depth_changed(heard)
        elif isinstance(heard, _WorkChanged):
            await self._mark_work_changed(heard)
        elif isinstance(heard, _Ready):
            self._hub.free(heard.workspace_id)
            await self._retry(heard.workspace_id)
            await self._check_lost()
        else:
            await self._check_lost()

    async def _mark_depth_changed(self, heard: _DepthLost) -> None:
        batches = await self._batches.list_batches()
        for key in pick_ended(batches, self._sessions, heard.workspace_id, heard.session):
            _, progress = await self._find(key)
            if progress is not None and progress.state == "running":
                self._end_span(key, "stuck")
                await self._move(key, mark_depth_changed)

    async def _mark_work_changed(self, heard: _WorkChanged) -> None:
        batches = await self._batches.list_batches()
        for key in pick_ended(batches, self._sessions, heard.workspace_id, heard.session):
            await self._move(key, partial(mark_work_changed, busy=heard.busy))

    async def _check_lost(self) -> None:
        batches = pick_live(await self._batches.list_batches())
        open_sessions = self._hosts.list_open_sessions()
        for key, reason in pick_lost(
            batches, self._sessions, open_sessions, self._jobs.running_keys
        ):
            self._end_span(key, "stuck")
            await self._move(key, partial(mark_stuck, reason=reason))

    async def _fill(self) -> None:
        batches = pick_live(await self._batches.list_batches())
        for batch in batches:
            starting = {key.entry for key in self._jobs.running_keys if key.batch == batch.name}
            for progress in pick_starts(batch, starting):
                self._launch(batch, progress)
        self._hub.fill(batches)

    async def _retry(self, workspace_id: str) -> None:
        for batch in pick_live(await self._batches.list_batches()):
            for progress in pick_waiting(batch, workspace_id):
                self._launch(batch, progress)
            starting = {key.entry for key in self._jobs.running_keys if key.batch == batch.name}
            self._freed_in_flight |= {
                RepoKey(batch=batch.name, entry=entry)
                for entry in pick_freed(batch, starting, workspace_id)
            }

    async def _retry_freed(self) -> None:
        ended = self._freed_in_flight - self._jobs.running_keys
        self._freed_in_flight -= ended
        for key in ended:
            batch, progress = await self._find(key)
            if batch is not None and progress is not None and is_waiting(batch, progress):
                self._launch(batch, progress)

    async def _note_ending(self, heard: _Ended) -> None:
        batches = await self._batches.list_batches()
        for key in pick_ended(batches, self._sessions, heard.workspace_id, heard.session):
            self._unsaved_endings[key] = (*self._unsaved_endings.get(key, ()), heard.event)

    async def _end_noted(self) -> None:
        """Move on each repository by the endings noted of it, oldest first, then start its next
        stage; a stage started before the endings after it were saved would set its repository
        running again over what they made it."""
        for key in tuple(self._unsaved_endings):
            if await self._end_kept(key):
                await self._start_next_stage(key)

    async def _end_kept(self, key: RepoKey) -> bool:
        for event in self._unsaved_endings.get(key, ()):
            await self._end_stage(key, event)
            if key not in self._unsaved_endings:
                return False
            self._unsaved_endings[key] = self._unsaved_endings[key][1:]
        return self._unsaved_endings.pop(key, None) is not None

    async def _end_stage(self, key: RepoKey, event: AutoEnded) -> None:
        await self._batches.update(
            key.batch, partial(self._end_batch, entry=key.entry, event=event)
        )
        self._end_span(key, event.outcome)

    def _end_batch(self, batch: BatchSummary, entry: str, event: AutoEnded) -> BatchSummary:
        progress = find_repo(batch, entry)
        workspace_id = None if progress is None else progress.workspace_id
        path = None if workspace_id is None else self._hosts.find_path(workspace_id)
        return end_handing_off(batch, entry, event, path or entry)

    async def _start_next_stage(self, key: RepoKey) -> None:
        batch, progress = await self._find(key)
        if batch is not None and progress is not None and is_relaunched(progress):
            self._launch(batch, progress)

    async def _find(self, key: RepoKey) -> tuple[BatchSummary | None, RepoProgress | None]:
        batches = await self._batches.list_batches()
        batch = find_batch(batches, key.batch)
        return batch, None if batch is None else find_repo(batch, key.entry)

    def _carry_on(self, batch: BatchSummary, progress: RepoProgress, carry: Carry) -> None:
        key = RepoKey(batch=batch.name, entry=progress.repo)
        if self._jobs.is_running(key):
            return
        self._carrying[key] = carry
        self._launch(batch, progress)

    def _launch(self, batch: BatchSummary, progress: RepoProgress) -> None:
        key = RepoKey(batch=batch.name, entry=progress.repo)
        if self._jobs.is_running(key):
            return
        carry = self._carrying.pop(key, None)
        self._unsaved_failures.pop(key, None)
        stage = batch.spec.stages[progress.stage]
        start = (
            partial(self._start_repo, key, progress, stage)
            if carry is None
            else partial(self._carry_repo, key, progress, carry)
        )
        self._jobs.start(key, partial(self._guarded, key, start))

    def _end_job(self, key: RepoKey, freeing: _Freeing) -> None:
        if freeing == "freed" or key in self._freed_in_flight:
            self.wake()

    async def _guarded(self, key: RepoKey, work: Callable[[], Awaitable[None]]) -> _Freeing:
        try:
            await work()
        except Exception as exc:
            log_unexpected("Couldn't start a batch's repository", exc)
            if isinstance(exc, StoreFailed):
                self._retry_later()
            return await self._free(key, str(exc))
        return "freed"

    async def _free(self, key: RepoKey, reason: str) -> _Freeing:
        self._end_span(key, "failed")
        try:
            _, progress = await self._find(key)
            if progress is None or free_start(progress, reason) is None:
                return "held"
            await self._move(key, partial(fail_start, reason=reason))
        except StoreFailed as exc:
            log_unexpected("Couldn't free a batch's repository", exc)
            self._unsaved_failures[key] = reason
            self._retry_later()
            return "held"
        return "freed"

    async def _start_repo(self, key: RepoKey, progress: RepoProgress, stage: StageSpec) -> None:
        async with open_driver(self._connect) as driver:
            workspace_id = progress.workspace_id or await self._serve(driver, key)
            if workspace_id is None:
                return
            if not await self._is_running(key):
                await self._move(key, hold_stopped)
                return
            await self._open(driver, key, workspace_id, (progress.stage, stage))

    async def _carry_repo(self, key: RepoKey, progress: RepoProgress, carry: Carry) -> None:
        async with open_driver(self._connect) as driver:
            workspace_id = await self._serve_carried(driver, key, progress)
            if workspace_id is None:
                return
            if not await self._attach_session(driver, key, workspace_id):
                await self._note_carry(key, carry)
                return
            await self._move(key, mark_running)
            if key not in self._stage_spans:
                self._begin_span(key, workspace_id, progress.stage)
            await self._send_or_stick(driver, key, choose_carry(carry, driver.tasks))

    async def _serve_carried(
        self, driver: Driver, key: RepoKey, progress: RepoProgress
    ) -> str | None:
        workspace_id = progress.workspace_id or await self._serve(driver, key)
        if workspace_id is None or await self._is_running(key):
            return workspace_id
        if progress.workspace_id is None:
            await self._move(key, hold_stopped)
        return None

    async def _note_carry(self, key: RepoKey, carry: Carry) -> None:
        _, progress = await self._find(key)
        if progress is not None and progress.state == "waiting":
            self._carrying[key] = carry

    async def _is_running(self, key: RepoKey) -> bool:
        batch, _ = await self._find(key)
        return batch is not None and batch.state == "running"

    async def _serve(self, driver: Driver, key: RepoKey) -> str | None:
        if classify_entry(key.entry) == "clone_url":
            return await self._clone(driver, key)
        return await self._add(driver, key)

    async def _clone(self, driver: Driver, key: RepoKey) -> str | None:
        await self._move(key, mark_cloning)
        answer = await driver.ask(AddWorkspace(url=key.entry))
        cloned = (
            answer if isinstance(answer, CommandRefused) else await driver.wait_for_clone(key.entry)
        )
        if isinstance(cloned, CommandRefused | ErrorOccurred):
            await self._move(key, partial(mark_failed, reason=cloned.message))
            return None
        await self._move(key, partial(mark_served, workspace_id=cloned, added=True))
        return cloned

    async def _add(self, driver: Driver, key: RepoKey) -> str | None:
        facts = await self._workspaces.read_path_facts(key.entry)
        served = find_served(driver.catalog.workspaces, facts.resolved)
        answer = await driver.ask(AddWorkspace(path=key.entry))
        workspace_id = find_served(driver.catalog.workspaces, facts.resolved)
        failure = find_add_failure(answer, workspace_id, facts)
        if workspace_id is not None:
            await self._move(
                key, partial(mark_served, workspace_id=workspace_id, added=served is None)
            )
        if failure is not None:
            await self._move(key, partial(mark_failed, reason=failure))
            return None
        return workspace_id

    async def _open(
        self, driver: Driver, key: RepoKey, workspace_id: str, stage: tuple[int, StageSpec]
    ) -> None:
        if await self._attach_session(driver, key, workspace_id):
            await self._run_stage(driver, key, workspace_id, stage)

    async def _attach_session(self, driver: Driver, key: RepoKey, workspace_id: str) -> bool:
        workspace = find_workspace(driver.catalog.workspaces, workspace_id)
        opening = choose_opening(workspace, key.batch)
        if isinstance(opening, Hold):
            await self._move(key, partial(hold_repo, hold=opening))
            return False
        attach = Attach(workspace=workspace_id, session=opening.session)
        switch = () if opening.switch is None else (opening.switch,)
        refusal = await driver.ask_each(attach, *switch)
        if refusal is not None:
            await self._move(
                key, partial(refuse_opening, code=refusal.code, reason=refusal.message)
            )
            return False
        assert driver.viewed is not None, "Attaching answers with the session's Snapshot."
        self._places.put(key, SessionPlace(workspace_id=workspace_id, session=driver.viewed))
        return True

    async def _run_stage(
        self, driver: Driver, key: RepoKey, workspace_id: str, stage: tuple[int, StageSpec]
    ) -> None:
        index, spec = stage
        await self._move(key, mark_running)
        self._begin_span(key, workspace_id, index)
        sent = await self._send_or_stick(
            driver,
            key,
            SetPlannerDepth(depth="auto"),
            SendMessage(agent=PLANNER, text=word_stage_message(spec)),
        )
        if sent == "stopped":
            await self._move(key, hold_stopped)

    async def _send_or_stick(
        self, driver: Driver, key: RepoKey, *commands: SetPlannerDepth | SendMessage | RunTasks
    ) -> _Sent:
        """Send each of ``commands`` in turn while the batch of ``key`` is running, and return how
        far that got. Each is checked for just before it's sent, with nothing between that a stop
        could land in, so a stop as a session is attached to holds back what's sent there."""
        for command in commands:
            if not await self._is_running(key):
                self._end_span(key, "stopped")
                return "stopped"
            answer = await driver.ask(command)
            if isinstance(answer, CommandRefused):
                self._end_span(key, "refused")
                await self._move(key, partial(mark_stuck, reason=answer.message))
                return "stuck"
        return "sent"

    async def _move(self, key: RepoKey, change: Callable[[RepoProgress], RepoProgress]) -> None:
        await self._batches.update(key.batch, partial(move_repo, entry=key.entry, change=change))

    def _begin_span(self, key: RepoKey, workspace_id: str, stage: int) -> None:
        attributes: Attributes = {
            AttributeKey.BATCH_NAME: key.batch,
            AttributeKey.WORKSPACE_ID: workspace_id,
            AttributeKey.BATCH_STAGE: stage,
        }
        self._stage_spans[key] = self._telemetry.start(SpanName.BATCH_STAGE, attributes)

    def _end_span(self, key: RepoKey, outcome: str) -> None:
        span = self._stage_spans.pop(key, None)
        if span is not None:
            span.set(**{AttributeKey.BATCH_OUTCOME: outcome})
            span.end()


def _note_owed(owed: tuple[_Owed, ...], heard: _Heard) -> tuple[_Owed, ...]:
    """The things heard and owed once ``heard`` is heard after ``owed``; a wake isn't kept, nor
    something owed already that is handled alike each time, but an auto ending and work starting
    or ending always are."""
    in_order = isinstance(heard, _Ended | _WorkChanged)
    if isinstance(heard, _Wake) or (heard in owed and not in_order):
        return owed
    return (*owed, heard)


def _list_keys(noted: Mapping[RepoKey, object], name: str) -> list[RepoKey]:
    return [key for key in noted if key.batch == name]


def _hear_of(workspace_id: str, envelope: EventEnvelope) -> _Heard | None:
    event = envelope.payload
    session = envelope.session
    heard = None if session is None else _hear_in_session(workspace_id, session, event)
    return heard or _hear_in_workspace(workspace_id, event)


def _hear_in_session(workspace_id: str, session: str, event: Event) -> _Heard | None:
    if isinstance(event, AutoEnded):
        return _Ended(workspace_id, session, event)
    if is_work_change(event):
        return _WorkChanged(workspace_id, session, event.busy)
    return _DepthLost(workspace_id, session) if is_depth_lost(event) else None


def _hear_in_workspace(workspace_id: str, event: Event) -> _Heard | None:
    if can_free_waiting(event):
        return _Ready(workspace_id)
    if isinstance(event, SessionStateChanged) and event.active:
        return _Check()
    return None
