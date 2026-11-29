"""The batches the server keeps: starting one, its paths confined to the browsable root and
checked by what's at them, listing them, and running them, each change told to every
connection."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from pathlib import PurePath
from typing import Literal

from orbit.agent.application.batch_frontend import Driver, Frontend, open_driver
from orbit.agent.application.browsing import Browsing
from orbit.agent.application.failures import log_unexpected
from orbit.agent.application.ports import BatchStore, StoreFailed
from orbit.agent.application.workspace_source import WorkspaceSource
from orbit.agent.domain.batch_file import PathFacts, list_named_paths
from orbit.agent.domain.batches import (
    IN_FLIGHT,
    NOT_REPOSITORY,
    NOT_SERVED,
    Hold,
    can_free_waiting,
    check_batch_path,
    choose_opening,
    end_stage,
    fail_start,
    find_repo,
    find_served,
    find_workspace,
    hold_repo,
    list_held_paths,
    mark_cloning,
    mark_failed,
    mark_running,
    mark_served,
    mark_stuck,
    move_repo,
    pick_starts,
    pick_waiting,
    put_batch,
    refuse_opening,
    start_batch,
    word_stage_message,
)
from orbit.agent.domain.clones import local_clone_source
from orbit.execution.cancelling import stop_all
from orbit.protocol import (
    PLANNER,
    AddWorkspace,
    Attach,
    AutoEnded,
    BatchesChanged,
    CommandAccepted,
    CommandRefused,
    ErrorOccurred,
    Event,
    EventEnvelope,
    SendMessage,
    SetPlannerDepth,
)
from orbit.protocol.batches import (
    BatchSpec,
    BatchSummary,
    RepoProgress,
    StageSpec,
    classify_entry,
)
from orbit.tracing import Attributes, SpanHandle, Telemetry, no_span

STAGE_SPAN = "orbit.batch.stage"
"""The span each stage a repository of a batch runs is recorded in."""

type _Key = tuple[str, str]
"""A repository of a batch: the batch's name and the repository's entry."""


class Batches:
    """The batches kept in ``store``, read from it once first asked for, each change told with
    ``changed`` as a ``BatchesChanged`` holding them all; the paths a batch names are confined
    by ``browsing``, if given, and read by ``workspaces``. One is started at a time, as each
    reads the others across the store's awaits."""

    def __init__(
        self,
        store: BatchStore,
        workspaces: WorkspaceSource,
        browsing: Browsing | None,
        changed: Callable[[Event], None],
    ) -> None:
        self._store = store
        self._workspaces = workspaces
        self._browsing = browsing
        self._changed = changed
        self._kept: tuple[BatchSummary, ...] | None = None
        self._reading = asyncio.Lock()
        self._changing = asyncio.Lock()

    async def list_batches(self) -> tuple[BatchSummary, ...]:
        """Every batch kept, in the order they were started; raises :class:`ReadFailed` when
        the store can't read them."""
        async with self._reading:  # Read once, so a start meanwhile isn't read over.
            if self._kept is None:
                self._kept = tuple(await self._store.list_batches())
            return self._kept

    async def start(self, spec: BatchSpec) -> None:
        """Keep the batch ``spec`` starts, as :func:`start_batch` says, given what's at the
        paths it names, then tell every batch.

        Raises :class:`Refused` as :func:`start_batch` does, and as ``invalid`` for a path that
        isn't absolute or, with its symlinks followed, or its repository's top level, is
        outside the browsable root, or for a ``file://`` entry whose path is; and
        :class:`StoreFailed` when the store can't read or keep them.
        """
        facts = await self._read_facts(spec)
        async with self._changing:
            kept = await self.list_batches()
            held = await self._read_held_facts(kept, facts)
            batch = start_batch(spec, kept, {**held, **facts})
            await self._keep(batch)

    async def update(self, name: str, change: Callable[[BatchSummary], BatchSummary]) -> None:
        """Keep the batch ``name`` as ``change`` makes it of the one kept, and tell every batch,
        unless it's unchanged; nothing if there's no batch ``name``. Raises
        :class:`StoreFailed` when the store can't read or keep it, keeping it unchanged."""
        async with self._changing:
            kept = await self.list_batches()
            batch = next((each for each in kept if each.name == name), None)
            changed = batch if batch is None else change(batch)
            if changed != batch and changed is not None:
                await self._keep(changed)

    async def _keep(self, batch: BatchSummary) -> None:
        """Save ``batch``, in place of the one of its name if any, and tell every batch."""
        await self._store.save_batch(batch)
        kept = put_batch(await self.list_batches(), batch)
        self._kept = kept
        self._changed(BatchesChanged(batches=kept))

    async def _read_facts(self, spec: BatchSpec) -> dict[str, PathFacts]:
        """What's at each path ``spec`` names, by the path as it names it, each confined first,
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
        self, kept: tuple[BatchSummary, ...], facts: dict[str, PathFacts]
    ) -> dict[str, PathFacts]:
        """What's at each path the unfinished batches among ``kept`` hold, by the path as they
        name it, but for those ``facts`` has already."""
        paths = [path for path in list_held_paths(kept) if path not in facts]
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
class _Wake:
    """Start what there are places for."""


type _Heard = _Ended | _Ready | _Wake
"""What the runner hears, one at a time."""

type _Place = Literal["freed", "held"]
"""Whether starting a repository may have freed its place, or left it held: still queued, so
starting it again at once would only fail again."""


class BatchRunner:
    """Runs the running ``batches``: at most ``parallel`` repositories of each in flight, the
    rest queued, each repository's workspace added from its path or URL as its turn comes, read
    from ``workspaces``, and its stages run one after another in its session named ``batch:
    <name>``, at the ``auto`` depth, as the domain's rules say. It drives the hosts through
    connections from ``connect``, sending only what a frontend sends, so their refusals and modes
    apply, and hears their events through :meth:`observe`. Each stage a repository runs is
    recorded in an ``orbit.batch.stage`` span of ``telemetry``.

    It's long-lived background work, started with no span current; what it hears is handled one
    at a time, and each repository it starts is driven in a task of its own. A failure that
    escapes one is logged, its stage's span ended, and the repository moved as
    :func:`fail_start` says, freeing its place; one still queued, as when that move or the first
    fails to be saved, is started again once something more is heard. An auto ending that fails
    to be saved is kept, and moves its repository on once something more is heard."""

    def __init__(
        self,
        batches: Batches,
        connect: Callable[[], Frontend],
        workspaces: WorkspaceSource,
        telemetry: Telemetry,
    ) -> None:
        self._batches = batches
        self._connect = connect
        self._workspaces = workspaces
        self._telemetry = telemetry
        self._heard: asyncio.Queue[_Heard] = asyncio.Queue()
        self._loop: asyncio.Task[None] | None = None
        self._jobs: dict[_Key, asyncio.Task[_Place]] = {}
        self._sessions: dict[_Key, str] = {}  # Each repository's batch session, once opened.
        self._spans: dict[_Key, SpanHandle] = {}  # The stage each repository runs.
        self._endings: dict[_Key, tuple[AutoEnded, ...]] = {}  # Heard, not yet saved.
        self._freed: frozenset[_Key] = frozenset()  # Freed while in flight, maybe left waiting.

    def start(self) -> None:
        """Start running the batches, filling their places; called once."""
        with no_span():
            self._loop = asyncio.create_task(self._run())
        self.wake()

    def wake(self) -> None:
        """Have the places free filled, as when a batch is started."""
        self._heard.put_nowait(_Wake())

    def observe(self, workspace_id: str, envelope: EventEnvelope) -> None:
        """Note what ``envelope``, just published in the workspace ``workspace_id``, means for
        the batches: a session's auto goal ended, its open session went idle, or this orbit took
        its repository over."""
        event = envelope.payload
        if isinstance(event, AutoEnded) and envelope.session is not None:
            self._heard.put_nowait(_Ended(workspace_id, envelope.session, event))
        elif can_free_waiting(event):
            self._heard.put_nowait(_Ready(workspace_id))

    async def close(self) -> None:
        """Stop running the batches, and every repository being started, ending the stages'
        spans."""
        loop = () if self._loop is None else (self._loop,)
        await stop_all((*loop, *self._jobs.values()))
        for span in self._spans.values():
            span.end()
        self._spans.clear()

    async def _run(self) -> None:
        """Handle what's heard, one at a time, then fill the places free."""
        while True:
            heard = await self._heard.get()
            try:
                await self._hear(heard)
                await self._end_noted()
                await self._retry_freed()
                await self._fill()
            except StoreFailed as exc:
                log_unexpected("Couldn't move the batches on", exc)

    async def _hear(self, heard: _Heard) -> None:
        """Handle ``heard``: note it for the repositories whose stage it ended, or start again
        those waiting in the workspace it freed."""
        if isinstance(heard, _Ended):
            await self._note_ending(heard)
        elif isinstance(heard, _Ready):
            await self._retry(heard.workspace_id)

    async def _fill(self) -> None:
        """Start the repositories each batch has places for, as :func:`pick_starts` says."""
        for batch in await self._batches.list_batches():
            starting = {entry for name, entry in self._jobs if name == batch.name}
            for progress in pick_starts(batch, starting):
                self._launch(batch, progress)

    async def _retry(self, workspace_id: str) -> None:
        """Start again each repository of a running batch waiting in the workspace
        ``workspace_id``, as :func:`pick_waiting` says, and note those being started that may be
        in it, as one may find it busy from what it read before it was freed, and be left
        waiting once its start ends."""
        for batch in await self._batches.list_batches():
            for progress in pick_waiting(batch, workspace_id):
                self._launch(batch, progress)
            self._freed |= {
                (batch.name, progress.repo)
                for progress in batch.repos
                if (batch.name, progress.repo) in self._jobs
                and progress.workspace_id in (workspace_id, None)
            }

    async def _retry_freed(self) -> None:
        """Start again each repository noted freed while it was being started, once its start
        has ended, if that left it waiting, each forgotten then."""
        ended = self._freed - self._jobs.keys()
        self._freed -= ended
        for key in ended:
            batch, progress = await self._find(key)
            if batch is not None and progress is not None and _is_waiting(batch, progress):
                self._launch(batch, progress)

    async def _note_ending(self, heard: _Ended) -> None:
        """Note ``heard`` after the endings noted already of each repository whose batch
        session it's of."""
        for batch in await self._batches.list_batches():
            for progress in batch.repos:
                key = (batch.name, progress.repo)
                if progress.workspace_id == heard.workspace_id and (
                    self._sessions.get(key) == heard.session
                ):
                    self._endings[key] = (*self._endings.get(key, ()), heard.event)

    async def _end_noted(self) -> None:
        """Move on each repository by the endings noted of it, oldest first, each forgotten once
        it's saved; raises :class:`StoreFailed`, keeping it and those after it, when one can't
        be."""
        for key, events in tuple(self._endings.items()):
            for event in events:
                await self._end_stage(key, event)
                self._endings[key] = self._endings[key][1:]
            del self._endings[key]

    async def _end_stage(self, key: _Key, event: AutoEnded) -> None:
        """Move on the repository ``key``, if it's still kept, as auto ending with ``event``
        says, then end its stage's span, starting its next stage if it moves on to one, as
        running after an ending means."""
        await self._batches.update(key[0], partial(_end, entry=key[1], event=event))
        self._end_span(key, event.outcome)
        batch, progress = await self._find(key)
        if batch is not None and progress is not None and progress.state == "running":
            self._launch(batch, progress)

    async def _find(self, key: _Key) -> tuple[BatchSummary | None, RepoProgress | None]:
        """The batch of the repository ``key`` and how far it has got in it, each if kept."""
        batches = await self._batches.list_batches()
        batch = next((each for each in batches if each.name == key[0]), None)
        return batch, None if batch is None else find_repo(batch, key[1])

    def _launch(self, batch: BatchSummary, progress: RepoProgress) -> None:
        """Start the repository ``progress`` is of, in ``batch``, at the stage it's at, in a
        task of its own, noted till it ends; nothing while one starts it already."""
        key = (batch.name, progress.repo)
        if key in self._jobs:
            return
        stage = batch.spec.stages[progress.stage]
        start = partial(self._start_repo, key, progress, stage)
        task = asyncio.create_task(self._guarded(key, start))
        self._jobs[key] = task
        task.add_done_callback(partial(self._forget, key))

    def _forget(self, key: _Key, task: asyncio.Task[_Place]) -> None:
        """Forget the task ``task`` that started the repository ``key``, then, if it may have
        freed its place, fill the places free."""
        self._jobs.pop(key)
        if not task.cancelled() and task.result() == "freed":
            self.wake()

    async def _guarded(self, key: _Key, work: Callable[[], Awaitable[None]]) -> _Place:
        """Run ``work``, starting the repository ``key``: whether its place may be free after.
        A failure that escapes it is logged instead, as nothing else awaits it, and the
        repository's place freed."""
        try:
            await work()
        except Exception as exc:
            log_unexpected("Couldn't start a batch's repository", exc)
            return await self._free(key, str(exc))
        return "freed"

    async def _free(self, key: _Key, reason: str) -> _Place:
        """End the span of the stage the repository ``key`` runs, if any, and, if it's in
        flight, move it as :func:`fail_start` says, for ``reason``: whether that freed its
        place; held, logged, if that can't be saved."""
        self._end_span(key, "failed")
        try:
            _, progress = await self._find(key)
            if progress is None or progress.state not in IN_FLIGHT:
                return "held"
            await self._move(key, partial(fail_start, reason=reason))
        except StoreFailed as exc:
            log_unexpected("Couldn't free a batch's repository", exc)
            return "held"
        return "freed"

    async def _start_repo(self, key: _Key, progress: RepoProgress, stage: StageSpec) -> None:
        """Start the repository ``key``, as ``progress`` says it is, at its ``stage``: serve its
        workspace, if it isn't yet, then open its batch session and give the planner the
        stage."""
        async with open_driver(self._connect) as driver:
            workspace_id = progress.workspace_id or await self._serve(driver, key)
            if workspace_id is not None:
                await self._open(driver, key, workspace_id, (progress.stage, stage))

    async def _serve(self, driver: Driver, key: _Key) -> str | None:
        """The workspace the repository ``key`` is served as, cloned for a URL; none, having it
        fail, if it can't be."""
        if classify_entry(key[1]) == "clone_url":
            return await self._clone(driver, key)
        return await self._add(driver, key)

    async def _clone(self, driver: Driver, key: _Key) -> str | None:
        """The workspace the clone of the repository ``key``'s URL is served as, cloning it
        meanwhile; none, having it fail with the reason, if the clone is refused or fails."""
        await self._move(key, mark_cloning)
        answer = await driver.ask(AddWorkspace(url=key[1]))
        cloned = (
            answer if isinstance(answer, CommandRefused) else await driver.wait_for_clone(key[1])
        )
        if isinstance(cloned, CommandRefused | ErrorOccurred):
            await self._move(key, partial(mark_failed, reason=cloned.message))
            return None
        await self._move(key, partial(mark_served, workspace_id=cloned, added=True))
        return cloned

    async def _add(self, driver: Driver, key: _Key) -> str | None:
        """The workspace the repository ``key``'s path is served as, added unless it's served
        already; none, having it fail with the reason, if adding it is refused, or it isn't a git
        repository."""
        facts = await self._workspaces.read_path_facts(key[1])
        served = find_served(driver.catalog.workspaces, facts.resolved)
        answer = await driver.ask(AddWorkspace(path=key[1]))
        workspace_id = find_served(driver.catalog.workspaces, facts.resolved)
        failure = _find_add_failure(answer, workspace_id, facts)
        if workspace_id is not None:
            await self._move(
                key, partial(mark_served, workspace_id=workspace_id, added=served is None)
            )
        if failure is not None:
            await self._move(key, partial(mark_failed, reason=failure))
            return None
        return workspace_id

    async def _open(
        self, driver: Driver, key: _Key, workspace_id: str, stage: tuple[int, StageSpec]
    ) -> None:
        """Open the batch session of the repository ``key``, served as ``workspace_id``, as
        :func:`choose_opening` says, and give its planner the ``stage``, by its index; or have the
        repository wait, or be stuck, as that says, or as the host's refusal does."""
        workspace = find_workspace(driver.catalog.workspaces, workspace_id)
        opening = choose_opening(workspace, key[0])
        if isinstance(opening, Hold):
            await self._move(key, partial(hold_repo, hold=opening))
            return
        attach = Attach(workspace=workspace_id, session=opening.session)
        switch = () if opening.switch is None else (opening.switch,)
        refusal = await driver.ask_each(attach, *switch)
        if refusal is not None:
            await self._move(
                key, partial(refuse_opening, code=refusal.code, reason=refusal.message)
            )
            return
        assert driver.viewed is not None, "Attaching answers with the session's Snapshot."
        self._sessions[key] = driver.viewed
        await self._run_stage(driver, key, workspace_id, stage)

    async def _run_stage(
        self, driver: Driver, key: _Key, workspace_id: str, stage: tuple[int, StageSpec]
    ) -> None:
        """Give the planner of the repository ``key``'s batch session, open in the workspace
        ``workspace_id``, the ``stage``, by its index, at the ``auto`` depth, the repository
        running it; stuck, with the refusal's message, if the host refuses that."""
        index, spec = stage
        await self._move(key, mark_running)
        self._begin_span(key, workspace_id, index)
        refusal = await driver.ask_each(
            SetPlannerDepth(depth="auto"),
            SendMessage(agent=PLANNER, text=word_stage_message(spec)),
        )
        if refusal is not None:
            self._end_span(key, "refused")
            await self._move(key, partial(mark_stuck, reason=refusal.message))

    async def _move(self, key: _Key, change: Callable[[RepoProgress], RepoProgress]) -> None:
        """Have the repository ``key`` as ``change`` makes it, kept and told; nothing if its
        batch, or it, is no longer kept."""
        await self._batches.update(key[0], partial(move_repo, entry=key[1], change=change))

    def _begin_span(self, key: _Key, workspace_id: str, stage: int) -> None:
        """Start the span of the stage ``stage`` the repository ``key``, served as
        ``workspace_id``, runs."""
        attributes: Attributes = {
            "orbit.batch.name": key[0],
            "orbit.workspace.id": workspace_id,
            "orbit.batch.stage": stage,
        }
        self._spans[key] = self._telemetry.start(STAGE_SPAN, attributes)

    def _end_span(self, key: _Key, outcome: str) -> None:
        """End the span of the stage the repository ``key`` runs, if any, with its
        ``outcome``."""
        span = self._spans.pop(key, None)
        if span is not None:
            span.set(**{"orbit.batch.outcome": outcome})
            span.end()


def _is_waiting(batch: BatchSummary, progress: RepoProgress) -> bool:
    """Whether the repository ``progress`` is of waits in ``batch``, to start again once its
    workspace is freed, as :func:`pick_waiting` says."""
    workspace_id = progress.workspace_id
    return workspace_id is not None and progress in pick_waiting(batch, workspace_id)


def _end(batch: BatchSummary, *, entry: str, event: AutoEnded) -> BatchSummary:
    """``batch`` once auto ended the stage of its repository ``entry`` as ``event`` says."""
    stages = len(batch.spec.stages)
    change = partial(end_stage, outcome=event.outcome, phases=event.phases, stages=stages)
    return move_repo(batch, entry, change)


def _find_add_failure(
    answer: CommandAccepted | CommandRefused, workspace_id: str | None, facts: PathFacts
) -> str | None:
    """Why a repository whose path ``AddWorkspace`` answered with ``answer``, served then as
    ``workspace_id``, with the ``facts`` of its path, fails, if it does: the refusal's message,
    its workspace not served, or its not being a git repository."""
    if isinstance(answer, CommandRefused):
        return answer.message
    if workspace_id is None:
        return NOT_SERVED
    return None if facts.kind == "repository" else NOT_REPOSITORY
