"""Handing a batch's stage results to its hub: serving the hub, opening its batch session there
as a repository's is opened, adding each handoff queued as a task, in order, and starting its
run, and counting each such task landed or failed as the hub's task events say."""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Literal, Protocol, TypeGuard

from orbit.agent.application.batch_frontend import Driver, Frontend, open_driver
from orbit.agent.application.failures import log_unexpected
from orbit.agent.application.workspace_source import WorkspaceSource
from orbit.agent.domain.batches import (
    Hold,
    HubOpening,
    choose_opening,
    find_served,
    find_workspace,
    is_hub_needed,
    is_unmerged,
    refuse_handoff,
    settle_handoffs,
    settle_hub_task,
    settle_released,
    take_handoff,
)
from orbit.execution.keyed_jobs import KeyedJobs
from orbit.protocol import (
    WORK_LANE,
    AddTask,
    AddWorkspace,
    Attach,
    CancelTurn,
    CommandRefused,
    Event,
    EventEnvelope,
    RunTasks,
    SessionStateChanged,
    TaskChanged,
    TaskMerged,
    TasksChanged,
    TaskSpec,
    TaskState,
)
from orbit.protocol.batches import BatchSummary


@dataclass(frozen=True)
class HubPlace:
    """The place of a batch's hub session: the hub's ``workspace_id`` and the ``session``'s id."""

    workspace_id: str
    session: str


@dataclass(frozen=True)
class HubTask:
    """A task in a hub: the hub's ``workspace_id`` and the task's ``task_id``."""

    workspace_id: str
    task_id: str


type _Reached = Literal["opened", "held"]
"""The point handing off reached: the hub's batch session opened, or held back from it."""

type _Added = Literal["added", "refused", "none"]
"""The outcome of adding a batch's next handoff: added, refused by the hub, or none to add."""


class KeptBatches(Protocol):
    """The questions the hub asks of the batches kept: listing them, and keeping one as a change
    makes it."""

    async def list_batches(self) -> tuple[BatchSummary, ...]: ...

    async def update(self, name: str, change: Callable[[BatchSummary], BatchSummary]) -> None: ...


class HubUnserved(Exception):
    """A batch's hub couldn't be served, as its message says."""


@dataclass(frozen=True)
class HubHeard:
    """The task event ``event``, or the change of state of the open session, was published in
    the session ``session`` of the workspace ``workspace_id``, a batch's hub session."""

    workspace_id: str
    session: str
    event: TaskChanged | TasksChanged | TaskMerged | SessionStateChanged


class Hub:
    """Hands the stage results of the batches kept in ``batches`` to their hubs: each hub
    served, its path read from ``workspaces``, and its batch session, named ``batch: <name>``,
    opened as a repository's is, through connections from ``connect``, while the hub's open
    session is idle; then each handoff queued is added there as a coder task, in order, while
    the batch isn't stopped, and the hub's run started. Each batch's hub is driven in a task of
    its own, one at a time; ``wake`` is called once one opened its hub session, so handoffs
    queued meanwhile are added, and ``retry`` once one failed, to try again later. A hub freed
    while a batch's task drives it is driven again once that task ends, if it left the batch
    waiting; a batch deleted has its task stopped.

    Each task handed off is counted landed or failed as the hub session's task events say, as
    :func:`settle_handoffs` does, and as the tasks its snapshot holds say as it's opened, so
    those that ended while the runner wasn't listening are counted too. A task completed while
    a set holds merges, its work waiting in the hub's tree, is counted only once that work lands
    or fails to, as the session's state, and its snapshot as it's opened, say it no longer
    waits. A completed task's merge is read from the task itself; for one that doesn't say,
    from the merges heard, so while the snapshot's transcript couldn't be read such a task
    stays noted, and the hub session is opened again later to read it."""

    def __init__(
        self,
        batches: KeptBatches,
        connect: Callable[[], Frontend],
        workspaces: WorkspaceSource,
        wake: Callable[[], None],
        retry: Callable[[], None],
    ) -> None:
        self._batches = batches
        self._connect = connect
        self._workspaces = workspaces
        self._wake = wake
        self._retry = retry
        self._places: dict[str, HubPlace] = {}  # Each batch's hub session, once opened.
        self._waiting: dict[str, str] = {}  # Batches waiting for their hub, by its workspace.
        self._jobs: KeyedJobs[str, _Reached] = KeyedJobs(self._end_job)
        self._freed: set[str] = set()  # Freed while their job was in flight, maybe left waiting.
        self._unmerged: set[HubTask] = set()  # Hub tasks whose work isn't on the base.
        self._held: dict[HubPlace, frozenset[str]] = {}  # Hub tasks whose work waits to merge.
        self._unread: set[str] = set()  # Batches whose hub transcript couldn't be read.

    def hear(self, workspace_id: str, envelope: EventEnvelope) -> HubHeard | None:
        """The meaning ``envelope``, just published in the workspace ``workspace_id``, has for
        the hubs: a task event in a hub session, or a change of state of one that's open, if it's
        one."""
        event = envelope.payload
        session = event.session if isinstance(event, SessionStateChanged) else envelope.session
        if session is None or HubPlace(workspace_id, session) not in self._places.values():
            return None
        if isinstance(event, TaskChanged | TasksChanged | TaskMerged) or _is_open(event):
            return HubHeard(workspace_id, session, event)
        return None

    async def settle(self, heard: HubHeard) -> None:
        """Count each task handed off that ``heard`` says ended, landed or failed; a merge that
        didn't land is noted, so its task fails as it's completed, or as its work stops waiting
        for merges to resume, until one lands. Raises :class:`StoreFailed` when the store can't
        keep it."""
        event = heard.event
        place = HubPlace(workspace_id=heard.workspace_id, session=heard.session)
        if isinstance(event, TaskMerged):
            self._note_merge(heard.workspace_id, event)
        elif isinstance(event, SessionStateChanged):
            await self._release(place, frozenset(event.waiting_to_merge))
        else:
            tasks = event.tasks if isinstance(event, TasksChanged) else (event.task,)
            for name in self._list_at(place):
                await self._settle_batch(name, place, tasks)

    def _list_at(self, place: HubPlace) -> list[str]:
        """The names of the batches whose hub session is at ``place``."""
        return [name for name, each in self._places.items() if each == place]

    async def _release(self, place: HubPlace, waiting: frozenset[str]) -> None:
        """Note that the hub session at ``place`` holds the work of the tasks ``waiting`` for
        merges to resume, and count each task handed off whose work no longer waits as
        :func:`settle_released` does, then forget the merges noted of them."""
        released = self._held.get(place, frozenset()) - waiting
        self._held[place] = waiting
        if not released:
            return
        workspace_id = place.workspace_id
        unmerged = {each.task_id for each in self._unmerged if each.workspace_id == workspace_id}
        for name in self._list_at(place):
            change = partial(settle_released, released=released, unlanded=unmerged)
            await self._batches.update(name, change)
        self._forget_merges(workspace_id, released)

    def _note_merge(self, workspace_id: str, merge: TaskMerged) -> None:
        """Note whether ``merge``, of a task in the hub served as ``workspace_id``, left its work
        on the base."""
        self._forget_merges(workspace_id, (merge.task_id,))
        if is_unmerged(merge):
            self._unmerged.add(HubTask(workspace_id=workspace_id, task_id=merge.task_id))

    def _forget_merges(self, workspace_id: str, task_ids: Collection[str]) -> None:
        """Forget the merges noted of the tasks ``task_ids`` in the hub served as
        ``workspace_id``."""
        forgotten = {HubTask(workspace_id=workspace_id, task_id=task_id) for task_id in task_ids}
        self._unmerged -= forgotten

    def free(self, workspace_id: str) -> None:
        """Let the batches waiting for their hub, served as ``workspace_id``, try again, as its
        open session went idle or this orbit took it over, and note each whose hub is being
        driven, as its job may yet leave it waiting from what it read before, to try again once
        that ends."""
        for name in [name for name, each in self._waiting.items() if each == workspace_id]:
            del self._waiting[name]
        self._freed |= self._jobs.running_keys

    def fill(self, batches: Sequence[BatchSummary]) -> None:
        """Start driving the hub of each of ``batches`` that :func:`is_hub_needed` says needs it,
        unless one drives it already, or it waits for its hub."""
        for batch in batches:
            hub = batch.spec.hub
            if hub is not None and self._is_due(batch):
                self._launch(batch.name, hub)

    def _is_due(self, batch: BatchSummary) -> bool:
        """Whether ``batch``'s hub is to be driven now: none drives it, it doesn't wait for its
        hub, and it needs it, as :func:`is_hub_needed` says."""
        name = batch.name
        opened = name in self._places and name not in self._unread
        opening: HubOpening = "opened" if opened else "unopened"
        idle = not self._jobs.is_running(name) and name not in self._waiting
        return idle and is_hub_needed(batch, opening)

    async def cancel(self, name: str) -> None:
        """Cancel the run of the batch ``name``'s hub session, if it was opened, as
        ``CancelTurn`` does; a refusal, as when nothing runs there, is passed over."""
        place = self._places.get(name)
        if place is None:
            return
        async with open_driver(self._connect) as driver:
            await driver.ask(Attach(workspace=place.workspace_id, session=place.session))
            await driver.ask(CancelTurn(lane=WORK_LANE))

    def forget(self, name: str) -> None:
        """Forget what's noted of the batch ``name``'s hub, as it's deleted, and stop the task
        driving it, if one does, so it notes nothing more of it, and a new batch of that name may
        drive its own."""
        self._places.pop(name, None)
        self._waiting.pop(name, None)
        self._freed.discard(name)
        self._unread.discard(name)
        self._jobs.cancel(name)

    async def close(self) -> None:
        """Stop driving every hub."""
        await self._jobs.close()

    def _launch(self, name: str, hub: str) -> None:
        """Drive the batch ``name``'s hub at ``hub`` in a task of its own, noted till it ends."""
        self._jobs.start(name, partial(self._guarded, name, hub))

    def _end_job(self, name: str, reached: _Reached) -> None:
        """Once the job that drove the batch ``name``'s hub has ended, reaching ``reached``,
        unstopped, have what's queued since handed off if it opened the hub session, or, if the
        hub was freed meanwhile and it left the batch waiting, have the hub driven again."""
        if self._release_freed(name) or reached == "opened":
            self._wake()

    def _release_freed(self, name: str) -> bool:
        """Let the batch ``name`` try again if its hub was freed while its task was in flight,
        as :meth:`free` notes, and that left it waiting: whether it did."""
        if name not in self._freed:
            return False
        self._freed.discard(name)
        return self._waiting.pop(name, None) is not None

    async def _guarded(self, name: str, hub: str) -> _Reached:
        """Drive the batch ``name``'s hub at ``hub``, as :meth:`_serve_hub` does: how far that
        got. A failure that escapes it is logged instead, as nothing else awaits it, and tried
        again later."""
        try:
            return await self._serve_hub(name, hub)
        except Exception as exc:
            log_unexpected("Couldn't hand a batch's results to its hub", exc)
            self._retry()
            return "held"

    async def _serve_hub(self, name: str, hub: str) -> _Reached:
        """Serve the batch ``name``'s hub at ``hub`` and open its batch session there, count the
        tasks handed off that its snapshot says ended, as the merges its transcript logged and
        the work it holds waiting for merges to resume say, then add each handoff queued as a task
        and start the run, if any was added: how far that got. A transcript that couldn't be read
        has the session opened again later, as :meth:`_note_heard` says."""
        async with open_driver(self._connect) as driver:
            place = await self._open(driver, name, hub)
            if place is None:
                return "held"
            self._held[place] = frozenset(driver.waiting)
            self._note_heard(name, place.workspace_id, driver.merges)
            await self._settle_batch(name, place, driver.tasks)
            if await self._add_queued(driver, name):
                await driver.ask(RunTasks())  # Refused while a run goes; added tasks join it.
            return "opened"

    def _note_heard(
        self, name: str, workspace_id: str, merges: Sequence[TaskMerged] | None
    ) -> None:
        """Note the ``merges`` the batch ``name``'s hub session, in the hub served as
        ``workspace_id``, logged, oldest first; none given, its transcript unread, the batch is
        noted so, and its session opened again once :attr:`_retry` says to try."""
        if merges is None:
            self._unread.add(name)
            self._retry()
            return
        self._unread.discard(name)
        for merge in merges:
            self._note_merge(workspace_id, merge)

    async def _open(self, driver: Driver, name: str, hub: str) -> HubPlace | None:
        """The place of the batch ``name``'s hub session, once ``hub`` is served and it's opened
        and attached to, as :func:`choose_opening` says; none, the batch waiting for the hub,
        while its open session is busy or another orbit owns it, or the host refuses. Raises
        :class:`HubUnserved` if ``hub`` can't be served."""
        facts = await self._workspaces.read_path_facts(hub)
        await driver.ask(AddWorkspace(path=hub))
        workspace_id = find_served(driver.catalog.workspaces, facts.resolved)
        if workspace_id is None:
            raise HubUnserved(f"The hub {hub} isn't served.")
        opening = choose_opening(find_workspace(driver.catalog.workspaces, workspace_id), name)
        if isinstance(opening, Hold):
            self._waiting[name] = workspace_id
            return None
        switch = () if opening.switch is None else (opening.switch,)
        attach = Attach(workspace=workspace_id, session=opening.session)
        if await driver.ask_each(attach, *switch) is not None:
            self._waiting[name] = workspace_id
            return None
        assert driver.viewed is not None, "Attaching answers with the session's Snapshot."
        place = HubPlace(workspace_id=workspace_id, session=driver.viewed)
        self._places[name] = place
        return place

    async def _add_queued(self, driver: Driver, name: str) -> bool:
        """Add each handoff the batch ``name`` has queued to the hub session ``driver`` is
        attached to, in order, while the batch isn't stopped, each taken off the queue once
        it's added, and counted failed if it's refused: whether any was added."""
        added = False
        while (added_next := await self._add_next(driver, name)) != "none":
            added = added or added_next == "added"
        return added

    async def _add_next(self, driver: Driver, name: str) -> _Added:
        """Add the first handoff the batch ``name`` has queued to the hub session ``driver`` is
        attached to, unless it's stopped, as :meth:`_add_queued` says: how that went."""
        prompt = await self._find_next(name)
        if prompt is None:
            return "none"
        before = {task.id for task in driver.tasks}
        answer = await driver.ask(AddTask(task=TaskSpec(prompt=prompt)))
        if isinstance(answer, CommandRefused):
            await self._batches.update(name, refuse_handoff)
            return "refused"
        task_id = next((task.id for task in driver.tasks if task.id not in before), None)
        await self._batches.update(name, partial(take_handoff, task_id=task_id))
        return "added"

    async def _find_next(self, name: str) -> str | None:
        """The first handoff the batch ``name`` has queued, if it's kept and not stopped."""
        batch = await self._find(name)
        if batch is None or batch.state == "stopped" or not batch.handoff_queue:
            return None
        return batch.handoff_queue[0]

    async def _settle_batch(self, name: str, place: HubPlace, tasks: Sequence[TaskState]) -> None:
        """Count each task the batch ``name`` handed off to its hub session at ``place`` that
        ``tasks`` says ended, as :func:`settle_handoffs` does, given the work the session holds
        waiting for merges to resume and the merges noted, unless its transcript was last
        unread, then forget the merges noted of those that ended."""
        workspace_id = place.workspace_id
        unlanded = (
            None
            if name in self._unread
            else {each.task_id for each in self._unmerged if each.workspace_id == workspace_id}
        )
        waiting = self._held.get(place, frozenset())
        change = partial(settle_handoffs, tasks=tasks, unlanded=unlanded, waiting=waiting)
        await self._batches.update(name, change)
        self._forget_merges(
            workspace_id,
            [task.id for task in tasks if settle_hub_task(task, unlanded, waiting) is not None],
        )

    async def _find(self, name: str) -> BatchSummary | None:
        """The batch ``name``, if it's kept."""
        batches = await self._batches.list_batches()
        return next((batch for batch in batches if batch.name == name), None)


def _is_open(event: Event) -> TypeGuard[SessionStateChanged]:
    """Whether ``event`` is the change of state of the workspace's open session, which alone
    says what work waits for merges to resume."""
    return isinstance(event, SessionStateChanged) and event.active
