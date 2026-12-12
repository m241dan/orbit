"""The batches the server keeps: starting one, its paths confined to the browsable root and
checked by what's at them, listing them, running them, stopping, resuming and deleting them, and
carrying them on after a restart, each change told to every connection."""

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
    find_batch_sessions,
    find_finish,
    find_repo,
    find_served,
    free_start,
    hold_repo,
    hold_stopped,
    is_depth_lost,
    is_relaunched,
    is_waiting,
    list_added,
    list_known_paths,
    mark_cloning,
    mark_depth_changed,
    mark_failed,
    mark_running,
    mark_served,
    mark_stuck,
    move_repo,
    pick_carried,
    pick_ended,
    pick_freed,
    pick_lost,
    pick_noted,
    pick_starts,
    pick_waiting,
    refuse_opening,
    restart_batch,
    resume_batch,
    start_batch,
    stop_batch,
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
"""The wait, after the store fails to save a change, before the batch runner tries again what that
left undone."""


class Batches:
    """The batches kept in ``store``, read from it once first asked for, each change told with
    ``changed`` as a ``BatchChanged`` holding the batch changed alone, or a ``BatchDeleted``,
    followed by a ``BatchFinished`` each time a change makes a batch ``finished``; the paths a
    batch names are confined by ``browsing``, if given, and read by ``workspaces``. One is
    started at a time, as each reads the others across the store's awaits."""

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
        self._reading = asyncio.Lock()
        self._changing = asyncio.Lock()

    async def list_batches(self) -> tuple[BatchSummary, ...]:
        """The batches kept, in the order they were started.

        Raises :class:`ReadFailed` when the store can't read them.
        """
        async with self._reading:  # Read once, so a start meanwhile isn't read over.
            if self._kept is None:
                self._kept = tuple(await self._store.list_batches())
            return self._kept

    async def start(
        self, spec: BatchSpec, starting: Callable[[str], Collection[str]]
    ) -> BatchUpdate | None:
        """Keep the batch ``spec`` starts, or the batch of its name updated, as :func:`start_batch`
        says, and return what the update did; none for a batch started anew.

        The repositories whose entries ``starting`` gives for its name are taken as started.
        ``starting`` is asked last, once the batch kept can't change, as a repository may be started
        meanwhile.

        Raises :class:`Refused` as :func:`start_batch` does, and as ``invalid`` for a path that
        isn't absolute or, with its symlinks followed, or its repository's top level, is outside the
        browsable root, or for a ``file://`` entry whose path is; and :class:`StoreFailed` when the
        store can't read or keep them.
        """
        facts = await self._read_facts(spec)
        async with self._changing:
            kept = await self.list_batches()
            held = await self._read_held_facts(kept, spec.name, facts)
            started = start_batch(spec, kept, {**held, **facts}, starting(spec.name))
            await self._keep(started.batch)
            return started.update

    async def update(self, name: str, change: Callable[[BatchSummary], BatchSummary]) -> None:
        """Keep the batch ``name`` as ``change`` makes it of the one kept, and tell it,
        unless it's unchanged; nothing if there's no batch ``name``. Raises
        :class:`StoreFailed` when the store can't read or keep it, keeping it unchanged."""
        async with self._changing:
            kept = await self.list_batches()
            batch = find_batch(kept, name)
            changed = batch if batch is None else change(batch)
            if changed != batch and changed is not None:
                await self._keep(changed)

    async def change(
        self, name: str, change: Callable[[BatchSummary], BatchSummary]
    ) -> tuple[BatchSummary, BatchSummary]:
        """The batch ``name`` as it was kept and as ``change`` makes it, keeping and telling the
        changed one unless it's unchanged.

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
        """Forget the batch ``name``, and tell that it's gone: the batch it was. Raises
        :class:`Refused`, coded ``unknown`` if there's no batch ``name`` and ``busy`` while it's
        running, as :func:`check_deletable` says, and :class:`StoreFailed` when the store can't
        read or delete it, keeping it."""
        async with self._changing:
            batch = find_batch_named(await self.list_batches(), name)
            check_deletable(batch)
            await self._store.delete_batch(name)
            self._kept = drop_batch(await self.list_batches(), name)
            await self._changed(BatchDeleted(name=name))
            return batch

    async def _keep(self, batch: BatchSummary) -> None:
        """Save ``batch``, in place of the one of its name if any, and tell it, and then that
        ``batch`` finished, if keeping it finished it, as :func:`find_finish` says."""
        await self._store.save_batch(batch)
        before = await self.list_batches()
        self._kept = put_batch(before, batch)
        await self._changed(BatchChanged(batch=batch))
        finish = find_finish(before, batch)
        if finish is not None:
            await self._changed(finish)

    async def _read_facts(self, spec: BatchSpec) -> dict[str, PathFacts]:
        """The facts of each path ``spec`` names, by the path as it names it, each confined first,
        as :meth:`start` says."""
        paths = list_named_paths(spec)
        for path in paths:
            check_batch_path(path, absolute=PurePath(path).is_absolute())
            await self._confine(path)
        await self._confine_sources(spec, paths)
        facts = {path: await self._workspaces.read_path_facts(path) for path in paths}
        for found in facts.values():
            if found.kind == "repository":
                await self._confine(found.resolved)  # Its work tree may reach above the root.
        return facts

    async def _read_held_facts(
        self, kept: tuple[BatchSummary, ...], name: str, facts: dict[str, PathFacts]
    ) -> dict[str, PathFacts]:
        """The facts of each path held by the unfinished batches among ``kept`` and by the batch
        ``name`` among them, by the path as they name it, but those ``facts`` has already."""
        paths = [path for path in list_known_paths(kept, name) if path not in facts]
        return {path: await self._workspaces.read_path_facts(path) for path in paths}

    async def _confine_sources(self, spec: BatchSpec, paths: tuple[str, ...]) -> None:
        """Refuse ``spec`` as ``invalid`` when one of its URL entries, those not among its
        ``paths``, is a ``file://`` URL to a path outside the browsable root, if there is one."""
        sources = (local_clone_source(entry) for entry in spec.repos if entry not in paths)
        for source in sources:
            if source is not None:
                await self._confine(source)

    async def _confine(self, path: str) -> None:
        """Refuse a batch naming ``path`` as ``invalid`` when it's outside the browsable root,
        if there is one, with its symlinks followed."""
        if self._browsing is not None:
            await self._browsing.confined(path)


@dataclass(frozen=True)
class _Ended:
    """Auto ended the goal of the session ``session`` of the workspace ``workspace_id``, as
    ``event`` says."""

    workspace_id: str
    session: str
    event: AutoEnded


@dataclass(frozen=True)
class _Ready:
    """The workspace ``workspace_id`` may let a repository waiting there open its batch
    session: its open session went idle, or this orbit took its repository over."""

    workspace_id: str


@dataclass(frozen=True)
class _DepthLost:
    """The session ``session`` of the workspace ``workspace_id`` left the ``auto`` depth."""

    workspace_id: str
    session: str


@dataclass(frozen=True)
class _Check:
    """A workspace may have stopped being served, or another session been opened in one."""


@dataclass(frozen=True)
class _Wake:
    """Start what there are places for."""


type _Owed = _Ended | _Ready | _DepthLost | _Check | HubHeard
"""The things the runner hears and handles, kept until they're handled."""

type _Heard = _Owed | _Wake
"""The things the runner hears, one at a time."""

type _Recovery = Literal["owed", "done"]
"""Whether carrying the batches on as the runner starts is still owed, as saving it failed, or
done."""

type _Sent = Literal["sent", "stopped", "stuck"]
"""The point sending a repository's batch session its commands reached: every one ``sent``, held
back as its batch ``stopped``, or ``stuck`` at one refused."""

type _Freeing = Literal["freed", "held"]
"""The effect starting a repository had on its place: ``"freed"``, as it may have, or ``"held"``,
still queued, so starting it again at once would only fail again."""


class BatchHosts(Protocol):
    """The workspace hosts as the batch runner asks of them directly, outside any connection.

    They give the open session of each workspace served and the path of one, and disarm a session's
    auto wake-up as ``ctrl+s`` does, until its planner hears a message, leaving its work running,
    which no command does.
    """

    def list_open_sessions(self) -> dict[str, str]: ...

    def find_path(self, workspace_id: str) -> str | None: ...

    async def hold_auto(self, workspace_id: str, session: str) -> None: ...


@dataclass(frozen=True, kw_only=True)
class RunnerParts:
    """The tools a :class:`BatchRunner` traces and waits with: the ``telemetry`` each stage's span
    is recorded in, and the ``sleep`` it waits :data:`RETRY_WAIT` with before trying a failed save
    again."""

    telemetry: Telemetry
    sleep: Sleep = sleep_for


class BatchRunner:
    """Runs the running ``batches``: at most ``parallel`` repositories of each in flight, the
    rest queued, each repository's workspace added from its path or URL as its turn comes, read
    from ``workspaces``, and its stages run one after another in its session named ``batch:
    <name>``, at the ``auto`` depth, as the domain's rules say; the result of each stage with a
    handoff that ends ``done`` is handed to the batch's hub, if it has one, as :class:`Hub`
    does, while the repository moves on. It drives the hosts through
    connections from ``connect``, sending only what a frontend sends, so their refusals and modes
    apply, and hears their events through :meth:`observe`. Each stage a repository runs is
    recorded in an ``orbit.batch.stage`` span of the ``telemetry`` of its ``parts``.

    A running repository whose batch session leaves the ``auto`` depth, whose workspace stops
    being served, or whose workspace has another session opened, as ``hosts`` tells, is stuck
    for that reason. :meth:`stop` stops a batch, disarming its running repositories' wake-ups
    through ``hosts``, and cancelling their work if asked; :meth:`resume` resumes one, its
    running repositories' batch sessions carrying on; :meth:`delete` deletes one, no longer
    serving the workspaces it added. As it starts, the running batches carry on where they
    were: their repositories starting or waiting start over, and their running ones' batch
    sessions carry on.

    It's long-lived background work, started with no span current; what it hears is handled one
    at a time, and each repository it starts is driven in a task of its own. A failure that
    escapes one is logged, its stage's span ended, and the repository moved as
    :func:`fail_start` says, freeing its place. When the store fails to save a change, the
    runner waits :data:`RETRY_WAIT`, through the ``sleep`` of its ``parts``, then tries again
    what that left undone, and so on until it's saved: a repository still queued, as when its
    first move fails to be saved, is started again; one whose move as :func:`fail_start` says
    failed to be saved is moved so again, freeing its place; an auto ending that failed to be
    saved, kept meanwhile, moves its repository on, oldest first, its next stage started once
    every one is saved; and anything else heard whose handling failed to be saved, kept
    meanwhile with what's heard after it, is handled again, oldest first, so a batch session
    that left ``auto`` still has its repository stuck, and repositories waiting in a workspace
    freed still start. Carrying the batches on as it starts, when that fails to be saved, is
    tried again so too, before anything heard is handled, until it's saved, and then never
    again. Anything heard meanwhile tries them again too."""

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
        self._sessions: dict[RepoKey, str] = {}  # Each repository's batch session, once opened.
        self._spans: dict[RepoKey, SpanHandle] = {}  # The stage each repository runs.
        self._endings: dict[RepoKey, tuple[AutoEnded, ...]] = {}  # Heard, not yet saved.
        self._freed: frozenset[RepoKey] = frozenset()  # Freed while in flight, maybe left waiting.
        self._carrying: dict[RepoKey, Carry] = {}  # Running, to carry on once next launched.
        self._unfreed: dict[RepoKey, str] = {}  # Failed, by why, but not saved as failed yet.
        self._owed: tuple[_Owed, ...] = ()  # Heard, not yet handled, oldest first.
        self._recovery: _Recovery = "owed"
        self._retrying = Background(self._report_retry)
        self._sleep = parts.sleep
        self._hub = Hub(batches, connect, workspaces, self.wake, self._retry_later)

    def start(self) -> None:
        """Start running the batches, filling their places; called once."""
        with no_span():
            self._loop = asyncio.create_task(self._run())
        self.wake()

    def wake(self) -> None:
        """Have the places free filled, as when a batch is started."""
        self._heard.put_nowait(_Wake())

    def check(self) -> None:
        """Have the running repositories checked for a workspace no longer served, or another
        session opened in theirs, as when the workspaces served change."""
        self._heard.put_nowait(_Check())

    def observe(self, workspace_id: str, envelope: EventEnvelope) -> None:
        """Note what ``envelope``, just published in the workspace ``workspace_id``, means for
        the batches: a session's auto goal ended, or it left the ``auto`` depth, its open session
        went idle, or another was opened, or this orbit took its repository over, or a task
        changed in a hub's batch session, or the work it holds waiting for merges to resume."""
        for heard in (self._hub.hear(workspace_id, envelope), _hear_of(workspace_id, envelope)):
            if heard is not None:
                self._heard.put_nowait(heard)

    def list_starting(self, name: str) -> frozenset[str]:
        """The entries of the repositories of the batch ``name`` being started now."""
        return frozenset(key.entry for key in self._jobs.running_keys if key.batch == name)

    async def stop(self, name: str, mode: BatchStopMode) -> None:
        """Stop the batch ``name``, as :func:`stop_batch` says, and disarm the auto wake-up of its
        running repositories' batch sessions; with ``mode`` ``now``, cancel their work too.

        Each wake-up stays disarmed until the planner hears a message, as the resume's, leaving its
        phase to finish. With ``now``, the task run and the planner's turn are cancelled too, as
        ``CancelTurn`` does, and so is the run of the hub's batch session; no more handoffs are
        added to the hub meanwhile.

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
        """Resume the batch ``name``, as :func:`resume_batch` says, have its running repositories'
        batch sessions carry on, and fill its places; nothing more for a batch running already.

        Each running repository's planner is told the batch was resumed, and the batch's queued
        handoffs are added to its hub. A repository being started still is left to its start.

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
        """The batch ``name``, kept as ``batch``, resumed, as :func:`resume_batch` says, its
        repositories being started now taken as started; asked once ``batch`` can't change."""
        return resume_batch(batch, starting=self.list_starting(name))

    async def delete(self, name: str) -> None:
        """Delete the batch ``name``, keeping its sessions, as :meth:`Batches.delete` does,
        forget what this noted of it, then stop serving each workspace it added, as
        ``RemoveWorkspace`` does without purging, skipping those that's refused for, such as
        those busy or viewed. Raises as :meth:`Batches.delete` does."""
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
        """The workspace and the batch session of each of ``batch``'s running repositories
        whose batch session is known."""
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
        """Cancel the task run and the planner's turn in the session ``session`` of the
        workspace ``workspace_id``, as ``CancelTurn`` does for each lane, attached to it; each
        refusal, as for a lane with nothing to cancel, or none at all, or a session that can't be
        attached to, is passed over."""
        async with open_driver(self._connect) as driver:
            await driver.ask(Attach(workspace=workspace_id, session=session))
            await driver.ask(CancelTurn(lane=WORK_LANE))
            await driver.ask(CancelTurn(lane=PLANNER_LANE))

    def _forget_batch(self, name: str) -> None:
        """Forget what's noted of the repositories of the batch ``name``, ending their stages'
        spans."""
        for key in _list_keys(self._spans, name):
            self._end_span(key, "deleted")
        for noted in (self._sessions, self._endings, self._carrying, self._unfreed):
            for key in _list_keys(noted, name):
                del noted[key]

    async def close(self) -> None:
        """Stop running the batches, and every repository being started, ending the stages'
        spans."""
        loop = () if self._loop is None else (self._loop,)
        await stop_all(loop)
        await self._jobs.close()
        await self._hub.close()
        await self._retrying.close()
        for span in self._spans.values():
            span.end()
        self._spans.clear()

    async def _run(self) -> None:
        """Handle what's heard, one at a time: carry on the batches as the runner starts, until
        that's saved, then handle what's heard and owed, then fill the places free. A repository
        freed while its start was in flight is started again before the frees left unsaved are
        retried, so being started again wins over a free its failed start couldn't save."""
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
        """Carry on the batches, as :meth:`_recover` does, unless that's done already, and return
        whether it's still owed.

        It's still owed when the store fails to save it, which is logged and tried again later, as
        :meth:`_retry_later` says. A control plane that doesn't answer is logged too, but then it's
        done, as what was saved is carried on.
        """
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
        """Handle what's heard and owed, oldest first, as :meth:`_hear` does, each forgotten once
        handled; raises :class:`StoreFailed`, keeping it and those after it, when one can't be
        saved."""
        while self._owed:
            await self._hear(self._owed[0])
            self._owed = self._owed[1:]

    def _retry_later(self) -> None:
        """Have the places free filled, and what a failed save left undone tried again, once
        :data:`RETRY_WAIT` has passed; nothing more while such a wait is under way already."""
        self._retrying.start(self._wake_after())

    async def _wake_after(self) -> None:
        """Wait out :data:`RETRY_WAIT`, then have the places free filled."""
        await self._sleep(RETRY_WAIT)
        self.wake()

    async def _report_retry(self, exc: Exception) -> None:
        """Log ``exc``, which escaped waiting to try again."""
        log_unexpected("Couldn't wait to move the batches on", exc)

    async def _free_unfreed(self) -> None:
        """Free each repository noted failed but not saved so, as :meth:`_free` does, each
        forgotten first, and noted again if it can't be saved still; one whose failed start
        hasn't ended yet is left to its end, which may start it again instead."""
        for key, reason in tuple(self._unfreed.items()):
            if self._jobs.is_running(key):
                continue
            del self._unfreed[key]
            await self._free(key, reason)

    async def _recover(self) -> None:
        """Carry on the running batches, as after a restart: their repositories cloning or
        waiting queued again, as :func:`restart_batch` says, and the batch sessions of their
        running ones carrying on, their runs started; then note the batch sessions of the
        repositories an auto ending still moves on, as :meth:`_note_sessions` does."""
        for batch in await self._batches.list_batches():
            await self._batches.update(batch.name, restart_batch)
        batches = await self._batches.list_batches()
        for batch in batches:
            for progress in pick_carried(batch):
                self._carry_on(batch, progress, "run")
        await self._note_sessions(batches)

    async def _note_sessions(self, batches: tuple[BatchSummary, ...]) -> None:
        """Note the batch session of each repository of ``batches`` that :func:`pick_noted`
        picks, found by its name in the catalog, as :func:`find_batch_sessions` says, so its
        auto ending is heard; nothing is sent to them. No connection is made if there are
        none."""
        if not any(pick_noted(batch) for batch in batches):
            return
        async with open_driver(self._connect) as driver:
            self._sessions.update(find_batch_sessions(batches, driver.catalog.workspaces))

    async def _hear(self, heard: _Owed) -> None:
        """Handle ``heard``: note it for the repositories whose stage it ended, make stuck those
        whose batch session it lost, or start again those waiting in the workspace it freed, or
        count the hub's tasks handed off that it says ended."""
        if isinstance(heard, HubHeard):
            await self._hub.settle(heard)
        elif isinstance(heard, _Ended):
            await self._note_ending(heard)
        elif isinstance(heard, _DepthLost):
            await self._mark_depth_changed(heard)
        elif isinstance(heard, _Ready):
            self._hub.free(heard.workspace_id)
            await self._retry(heard.workspace_id)
            await self._check_lost()
        else:
            await self._check_lost()

    async def _mark_depth_changed(self, heard: _DepthLost) -> None:
        """Make stuck each running repository whose batch session ``heard`` says left the
        ``auto`` depth, as :func:`mark_depth_changed` says, ending its stage's span."""
        batches = await self._batches.list_batches()
        for key in pick_ended(batches, self._sessions, heard.workspace_id, heard.session):
            _, progress = await self._find(key)
            if progress is not None and progress.state == "running":
                self._end_span(key, "stuck")
                await self._move(key, mark_depth_changed)

    async def _check_lost(self) -> None:
        """Make stuck each running repository whose batch session is no longer the open one of
        its workspace, as :func:`pick_lost` says, ending its stage's span."""
        batches = await self._batches.list_batches()
        open_sessions = self._hosts.list_open_sessions()
        for key, reason in pick_lost(
            batches, self._sessions, open_sessions, self._jobs.running_keys
        ):
            self._end_span(key, "stuck")
            await self._move(key, partial(mark_stuck, reason=reason))

    async def _fill(self) -> None:
        """Start the repositories each batch has places for, as :func:`pick_starts` says, and
        drive the hubs that need it, as :meth:`Hub.fill` says."""
        batches = await self._batches.list_batches()
        for batch in batches:
            starting = {key.entry for key in self._jobs.running_keys if key.batch == batch.name}
            for progress in pick_starts(batch, starting):
                self._launch(batch, progress)
        self._hub.fill(batches)

    async def _retry(self, workspace_id: str) -> None:
        """Start again each repository of a running batch waiting in the workspace
        ``workspace_id``, as :func:`pick_waiting` says, and note those being started it may
        affect, as :func:`pick_freed` says."""
        for batch in await self._batches.list_batches():
            for progress in pick_waiting(batch, workspace_id):
                self._launch(batch, progress)
            starting = {key.entry for key in self._jobs.running_keys if key.batch == batch.name}
            self._freed |= {
                RepoKey(batch=batch.name, entry=entry)
                for entry in pick_freed(batch, starting, workspace_id)
            }

    async def _retry_freed(self) -> None:
        """Start again each repository noted freed while it was being started, once its start
        has ended, if that left it waiting, each forgotten then."""
        ended = self._freed - self._jobs.running_keys
        self._freed -= ended
        for key in ended:
            batch, progress = await self._find(key)
            if batch is not None and progress is not None and is_waiting(batch, progress):
                self._launch(batch, progress)

    async def _note_ending(self, heard: _Ended) -> None:
        """Note ``heard`` after the endings noted already of each repository whose batch
        session it's of, as :func:`pick_ended` says."""
        batches = await self._batches.list_batches()
        for key in pick_ended(batches, self._sessions, heard.workspace_id, heard.session):
            self._endings[key] = (*self._endings.get(key, ()), heard.event)

    async def _end_noted(self) -> None:
        """Move on each repository by the endings noted of it, oldest first, each forgotten once
        it's saved, then start its next stage if it has moved on to one; raises
        :class:`StoreFailed`, keeping it and those after it, when one can't be. A stage started
        before the endings after it were saved would set its repository running again over
        what they made it. A repository whose batch is deleted meanwhile, forgetting its
        endings, is left there."""
        for key in tuple(self._endings):
            if await self._end_kept(key):
                await self._start_next_stage(key)

    async def _end_kept(self, key: RepoKey) -> bool:
        """Move on the repository ``key`` by each ending noted of it, oldest first, and return
        whether every one was saved, rather than forgotten with its batch, deleted meanwhile.

        Each ending is forgotten once it's saved.
        """
        for event in self._endings.get(key, ()):
            await self._end_stage(key, event)
            if key not in self._endings:
                return False
            self._endings[key] = self._endings[key][1:]
        return self._endings.pop(key, None) is not None

    async def _end_stage(self, key: RepoKey, event: AutoEnded) -> None:
        """Move on the repository ``key``, if it's still kept, as auto ending with ``event``
        says, its stage's handoff queued for the hub, as :func:`end_handing_off` says, then end
        its stage's span."""
        await self._batches.update(
            key.batch, partial(self._end_batch, entry=key.entry, event=event)
        )
        self._end_span(key, event.outcome)

    def _end_batch(self, batch: BatchSummary, entry: str, event: AutoEnded) -> BatchSummary:
        """The ``batch`` once auto ended the stage of its repository ``entry`` as ``event`` says, as
        :func:`end_handing_off` says.

        The repository's path is that of the workspace it's served as, or its entry while that isn't
        known.
        """
        progress = find_repo(batch, entry)
        workspace_id = None if progress is None else progress.workspace_id
        path = None if workspace_id is None else self._hosts.find_path(workspace_id)
        return end_handing_off(batch, entry, event, path or entry)

    async def _start_next_stage(self, key: RepoKey) -> None:
        """Start the next stage of the repository ``key``, if it's kept and an auto ending moved
        it on to one, as :func:`is_relaunched` says."""
        batch, progress = await self._find(key)
        if batch is not None and progress is not None and is_relaunched(progress):
            self._launch(batch, progress)

    async def _find(self, key: RepoKey) -> tuple[BatchSummary | None, RepoProgress | None]:
        """The batch of the repository ``key`` and how far it has got in it, each if kept."""
        batches = await self._batches.list_batches()
        batch = find_batch(batches, key.batch)
        return batch, None if batch is None else find_repo(batch, key.entry)

    def _carry_on(self, batch: BatchSummary, progress: RepoProgress, carry: Carry) -> None:
        """Have the batch session of the running repository of ``progress``, in ``batch``, carry on
        as ``carry`` says; nothing while a start of it is under way, which gives its planner its
        stage.

        The repository is noted to carry on, then launched, so :meth:`_launch` runs
        :meth:`_carry_repo` for it rather than starting a stage.
        """
        key = RepoKey(batch=batch.name, entry=progress.repo)
        if self._jobs.is_running(key):
            return
        self._carrying[key] = carry
        self._launch(batch, progress)

    def _launch(self, batch: BatchSummary, progress: RepoProgress) -> None:
        """Start the repository of ``progress``, in ``batch``, in a task of its own, noted until it
        ends; nothing while a start of it is under way already.

        It starts at the stage it's at, or has its batch session carry on, if it's noted to.
        """
        key = RepoKey(batch=batch.name, entry=progress.repo)
        if self._jobs.is_running(key):
            return
        carry = self._carrying.pop(key, None)
        self._unfreed.pop(key, None)  # Started again, its new start decides where it goes.
        stage = batch.spec.stages[progress.stage]
        start = (
            partial(self._start_repo, key, progress, stage)
            if carry is None
            else partial(self._carry_repo, key, progress, carry)
        )
        self._jobs.start(key, partial(self._guarded, key, start))

    def _end_job(self, key: RepoKey, freeing: _Freeing) -> None:
        """Fill the places free if the job that started the repository ``key``, having ended
        unstopped, says it ``"freed"`` its place, as ``freeing``, or if ``key`` was noted freed
        while it ran, so :meth:`_retry_freed` starts it again now rather than at some later
        wake."""
        if freeing == "freed" or key in self._freed:
            self.wake()

    async def _guarded(self, key: RepoKey, work: Callable[[], Awaitable[None]]) -> _Freeing:
        """Run ``work``, starting the repository ``key``: ``"freed"`` if its place may be free
        after, or ``"held"`` as :meth:`_free` says.
        A failure that escapes it is logged instead, as nothing else awaits it, and the
        repository's place freed; a failed save is tried again later, as :meth:`_retry_later`
        says."""
        try:
            await work()
        except Exception as exc:
            log_unexpected("Couldn't start a batch's repository", exc)
            if isinstance(exc, StoreFailed):
                self._retry_later()
            return await self._free(key, str(exc))
        return "freed"

    async def _free(self, key: RepoKey, reason: str) -> _Freeing:
        """End the span of the stage the repository ``key`` runs, if any, and, if
        :func:`free_start` frees its place, move it as :func:`fail_start` says, for ``reason``:
        ``"freed"`` if that freed its place, else ``"held"``; held too, logged, noted and tried
        again later, as :meth:`_retry_later` says, if that can't be saved."""
        self._end_span(key, "failed")
        try:
            _, progress = await self._find(key)
            if progress is None or free_start(progress, reason) is None:
                return "held"
            await self._move(key, partial(fail_start, reason=reason))
        except StoreFailed as exc:
            log_unexpected("Couldn't free a batch's repository", exc)
            self._unfreed[key] = reason
            self._retry_later()
            return "held"
        return "freed"

    async def _start_repo(self, key: RepoKey, progress: RepoProgress, stage: StageSpec) -> None:
        """Start the repository ``key``, as ``progress`` says it is, at its ``stage``: serve its
        workspace, if it isn't yet, then open its batch session and give the planner the
        stage; queued again, as :func:`hold_stopped` says, once served, or once its batch
        session is open, if its batch was stopped meanwhile."""
        async with open_driver(self._connect) as driver:
            workspace_id = progress.workspace_id or await self._serve(driver, key)
            if workspace_id is None:
                return
            if not await self._is_running(key):
                await self._move(key, hold_stopped)
                return
            await self._open(driver, key, workspace_id, (progress.stage, stage))

    async def _carry_repo(self, key: RepoKey, progress: RepoProgress, carry: Carry) -> None:
        """Have the batch session of the running repository ``key``, as ``progress`` says it
        is, carry on as ``carry`` says: serve its workspace, if it isn't, reopen its batch
        session, then send what :func:`choose_carry` chooses; or have it wait, noted to carry
        on still, or be stuck, as opening it says. Nothing once served if its batch isn't
        running any more, as :meth:`_serve_carried` says, nor sent if it stops meanwhile, as
        :meth:`_send_or_stick` says."""
        async with open_driver(self._connect) as driver:
            workspace_id = await self._serve_carried(driver, key, progress)
            if workspace_id is None:
                return
            if not await self._attach_session(driver, key, workspace_id):
                await self._note_carry(key, carry)
                return
            await self._move(key, mark_running)
            if key not in self._spans:
                self._begin_span(key, workspace_id, progress.stage)
            await self._send_or_stick(driver, key, choose_carry(carry, driver.tasks))

    async def _serve_carried(
        self, driver: Driver, key: RepoKey, progress: RepoProgress
    ) -> str | None:
        """The workspace the running repository ``key``, as ``progress`` says it is, is served
        as, serving it if it isn't, to carry on in while its batch is running; none if it can't
        be served, or its batch isn't running any more, queued again then, as
        :func:`hold_stopped` says, if served just now, as it may be left cloning."""
        workspace_id = progress.workspace_id or await self._serve(driver, key)
        if workspace_id is None or await self._is_running(key):
            return workspace_id
        if progress.workspace_id is None:
            await self._move(key, hold_stopped)
        return None

    async def _note_carry(self, key: RepoKey, carry: Carry) -> None:
        """Note that the repository ``key`` carries on as ``carry`` says once it's started
        again, if opening its batch session left it waiting."""
        _, progress = await self._find(key)
        if progress is not None and progress.state == "waiting":
            self._carrying[key] = carry

    async def _is_running(self, key: RepoKey) -> bool:
        """Whether the batch of the repository ``key`` is kept and running."""
        batch, _ = await self._find(key)
        return batch is not None and batch.state == "running"

    async def _serve(self, driver: Driver, key: RepoKey) -> str | None:
        """The workspace the repository ``key`` is served as, cloned for a URL; none, having it
        fail, if it can't be."""
        if classify_entry(key.entry) == "clone_url":
            return await self._clone(driver, key)
        return await self._add(driver, key)

    async def _clone(self, driver: Driver, key: RepoKey) -> str | None:
        """The workspace the clone of the repository ``key``'s URL is served as, cloning it
        meanwhile; none, having it fail with the reason, if the clone is refused or fails."""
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
        """The workspace the repository ``key``'s path is served as, added unless it's served
        already; none, having it fail with the reason, if adding it is refused, or it isn't a git
        repository."""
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
        """Open the batch session of the repository ``key``, served as ``workspace_id``, as
        :meth:`_attach_session` does, and give its planner the ``stage``, by its index."""
        if await self._attach_session(driver, key, workspace_id):
            await self._run_stage(driver, key, workspace_id, stage)

    async def _attach_session(self, driver: Driver, key: RepoKey, workspace_id: str) -> bool:
        """Whether the batch session of the repository ``key``, served as ``workspace_id``, is
        open and attached to, as :func:`choose_opening` says, noting it; else the repository
        waits, or is stuck, as that says, or as the host's refusal does."""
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
        self._sessions[key] = driver.viewed
        return True

    async def _run_stage(
        self, driver: Driver, key: RepoKey, workspace_id: str, stage: tuple[int, StageSpec]
    ) -> None:
        """Give the planner of the repository ``key``'s batch session, open in the workspace
        ``workspace_id``, the ``stage``, by its index, at the ``auto`` depth, the repository
        running it; stuck, with the refusal's message, if the host refuses that; queued again, as
        :func:`hold_stopped` says, if its batch stops before it's sent."""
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
        """Send each of ``commands`` in turn to the batch session of the repository ``key`` while
        its batch is running, and return how far that got.

        Each command is sent once the one before is accepted. The repository is stuck, with the
        refusal's message, if one is refused; its stage's span is ended then, or if its batch stops
        first. Each command is checked for just before it's sent, with nothing between that a stop
        could land in, so one that stops the batch as a session is attached to holds back what's
        sent there.
        """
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
        """Have the repository ``key`` as ``change`` makes it, kept and told; nothing if its
        batch, or it, is no longer kept."""
        await self._batches.update(key.batch, partial(move_repo, entry=key.entry, change=change))

    def _begin_span(self, key: RepoKey, workspace_id: str, stage: int) -> None:
        """Start the span of the stage ``stage`` the repository ``key``, served as
        ``workspace_id``, runs."""
        attributes: Attributes = {
            AttributeKey.BATCH_NAME: key.batch,
            AttributeKey.WORKSPACE_ID: workspace_id,
            AttributeKey.BATCH_STAGE: stage,
        }
        self._spans[key] = self._telemetry.start(SpanName.BATCH_STAGE, attributes)

    def _end_span(self, key: RepoKey, outcome: str) -> None:
        """End the span of the stage the repository ``key`` runs, if any, with its
        ``outcome``."""
        span = self._spans.pop(key, None)
        if span is not None:
            span.set(**{AttributeKey.BATCH_OUTCOME: outcome})
            span.end()


def _note_owed(owed: tuple[_Owed, ...], heard: _Heard) -> tuple[_Owed, ...]:
    """The things heard and owed once ``heard`` is heard after ``owed``: ``owed`` with ``heard``
    last.

    A wake isn't kept, as every pass fills the places free anyway; nor is something owed already
    that is handled alike each time. An auto ending is always kept, as each moves its repository on
    once more.
    """
    if isinstance(heard, _Wake) or (heard in owed and not isinstance(heard, _Ended)):
        return owed
    return (*owed, heard)


def _list_keys(noted: Mapping[RepoKey, object], name: str) -> list[RepoKey]:
    """The repositories of the batch ``name`` among those ``noted``."""
    return [key for key in noted if key.batch == name]


def _hear_of(workspace_id: str, envelope: EventEnvelope) -> _Heard | None:
    """The thing the runner hears of ``envelope``, just published in the workspace ``workspace_id``,
    if anything, as :meth:`BatchRunner.observe` says."""
    event = envelope.payload
    session = envelope.session
    heard = None if session is None else _hear_in_session(workspace_id, session, event)
    return heard or _hear_in_workspace(workspace_id, event)


def _hear_in_session(workspace_id: str, session: str, event: Event) -> _Heard | None:
    """The thing the runner hears of ``event``, published in the session ``session`` of the
    workspace ``workspace_id``: auto ending its goal, or its leaving the ``auto`` depth."""
    if isinstance(event, AutoEnded):
        return _Ended(workspace_id, session, event)
    return _DepthLost(workspace_id, session) if is_depth_lost(event) else None


def _hear_in_workspace(workspace_id: str, event: Event) -> _Heard | None:
    """The thing the runner hears of ``event``, published in the workspace ``workspace_id``: what
    may free a repository waiting there, or another session opened there."""
    if can_free_waiting(event):
        return _Ready(workspace_id)
    if isinstance(event, SessionStateChanged) and event.active:
        return _Check()
    return None
