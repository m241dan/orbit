from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Literal, Protocol, TypeGuard

from orbit.agent.application.batch_frontend import Driver, Frontend, open_driver
from orbit.agent.application.failures import log_unexpected
from orbit.agent.application.session_places import SessionPlaces
from orbit.agent.application.workspace_source import WorkspaceSource
from orbit.agent.domain.batches import (
    Hold,
    HubOpening,
    SessionPlace,
    choose_opening,
    find_served,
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
    TaskListChanged,
    TaskMerged,
    TaskSpec,
    TaskState,
    find_workspace,
)
from orbit.protocol.batches import BatchSummary, find_batch


@dataclass(frozen=True)
class HubTask:
    workspace_id: str
    task_id: str


type _Reached = Literal["opened", "held"]

type _Added = Literal["added", "refused", "none"]


class KeptBatches(Protocol):
    async def list_batches(self) -> tuple[BatchSummary, ...]: ...

    async def update(self, name: str, change: Callable[[BatchSummary], BatchSummary]) -> None: ...


class HubUnserved(Exception):
    pass


@dataclass(frozen=True)
class HubHeard:
    workspace_id: str
    session: str
    event: TaskChanged | TaskListChanged | TaskMerged | SessionStateChanged


class Hub:
    """Hands the stage results of the batches kept in ``batches`` to their hubs, driving each
    batch's hub in a task of its own, one at a time; ``wake`` is called once one opened its hub
    session, and ``retry`` once one failed, to try again later."""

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
        self._hub_places: SessionPlaces[str] = SessionPlaces()
        self._waiting: dict[str, str] = {}
        self._jobs: KeyedJobs[str, _Reached] = KeyedJobs(self._end_job)
        self._freed_in_flight: set[str] = set()
        self._unmerged: set[HubTask] = set()
        self._awaiting_merge: dict[SessionPlace, frozenset[str]] = {}
        self._unreadable_transcripts: set[str] = set()

    def hear(self, workspace_id: str, envelope: EventEnvelope) -> HubHeard | None:
        event = envelope.payload
        session = event.session if isinstance(event, SessionStateChanged) else envelope.session
        if session is None:
            return None
        if not self._list_at(SessionPlace(workspace_id=workspace_id, session=session)):
            return None
        if isinstance(event, TaskChanged | TaskListChanged | TaskMerged) or _is_open(event):
            return HubHeard(workspace_id, session, event)
        return None

    async def settle(self, heard: HubHeard) -> None:
        """Raises :class:`StoreFailed` when the store can't keep the count."""
        event = heard.event
        place = SessionPlace(workspace_id=heard.workspace_id, session=heard.session)
        if isinstance(event, TaskMerged):
            self._note_merge(heard.workspace_id, event)
        elif isinstance(event, SessionStateChanged):
            await self._release(place, frozenset(event.waiting_to_merge))
        else:
            tasks = event.changed if isinstance(event, TaskListChanged) else (event.task,)
            for name in self._list_at(place):
                await self._settle_batch(name, place, tasks)

    def _list_at(self, place: SessionPlace) -> tuple[str, ...]:
        return self._hub_places.list_at(place)

    async def _release(self, place: SessionPlace, waiting: frozenset[str]) -> None:
        released = self._awaiting_merge.get(place, frozenset()) - waiting
        self._awaiting_merge[place] = waiting
        if not released:
            return
        workspace_id = place.workspace_id
        unmerged = {each.task_id for each in self._unmerged if each.workspace_id == workspace_id}
        for name in self._list_at(place):
            change = partial(settle_released, released=released, unlanded=unmerged)
            await self._batches.update(name, change)
        self._forget_merges(workspace_id, released)

    def _note_merge(self, workspace_id: str, merge: TaskMerged) -> None:
        self._forget_merges(workspace_id, (merge.task_id,))
        if is_unmerged(merge):
            self._unmerged.add(HubTask(workspace_id=workspace_id, task_id=merge.task_id))

    def _forget_merges(self, workspace_id: str, task_ids: Collection[str]) -> None:
        forgotten = {HubTask(workspace_id=workspace_id, task_id=task_id) for task_id in task_ids}
        self._unmerged -= forgotten

    def free(self, workspace_id: str) -> None:
        for name in [name for name, each in self._waiting.items() if each == workspace_id]:
            del self._waiting[name]
        self._freed_in_flight |= self._jobs.running_keys

    def fill(self, batches: Sequence[BatchSummary]) -> None:
        for batch in batches:
            hub = batch.spec.hub
            if hub is not None and self._is_due(batch):
                self._launch(batch.name, hub)

    def _is_due(self, batch: BatchSummary) -> bool:
        name = batch.name
        opened = name in self._hub_places and name not in self._unreadable_transcripts
        opening: HubOpening = "opened" if opened else "unopened"
        idle = not self._jobs.is_running(name) and name not in self._waiting
        return idle and is_hub_needed(batch, opening)

    async def cancel(self, name: str) -> None:
        """Cancel the run of the batch ``name``'s hub session, if it was opened; a refusal, as when
        nothing runs there, is passed over."""
        place = self._hub_places.get(name)
        if place is None:
            return
        async with open_driver(self._connect) as driver:
            await driver.ask(Attach(workspace=place.workspace_id, session=place.session))
            await driver.ask(CancelTurn(lane=WORK_LANE))

    def forget(self, name: str) -> None:
        """Forget the batch ``name``'s hub, as it's deleted, and stop the task driving it, so a new
        batch of that name may drive its own."""
        self._hub_places.pop(name)
        self._waiting.pop(name, None)
        self._freed_in_flight.discard(name)
        self._unreadable_transcripts.discard(name)
        self._jobs.cancel(name)

    async def close(self) -> None:
        await self._jobs.close()

    def _launch(self, name: str, hub: str) -> None:
        self._jobs.start(name, partial(self._guarded, name, hub))

    def _end_job(self, name: str, reached: _Reached) -> None:
        if self._release_freed(name) or reached == "opened":
            self._wake()

    def _release_freed(self, name: str) -> bool:
        if name not in self._freed_in_flight:
            return False
        self._freed_in_flight.discard(name)
        return self._waiting.pop(name, None) is not None

    async def _guarded(self, name: str, hub: str) -> _Reached:
        try:
            return await self._serve_hub(name, hub)
        except Exception as exc:
            log_unexpected("Couldn't hand a batch's results to its hub", exc)
            self._retry()
            return "held"

    async def _serve_hub(self, name: str, hub: str) -> _Reached:
        async with open_driver(self._connect) as driver:
            place = await self._open(driver, name, hub)
            if place is None:
                return "held"
            self._awaiting_merge[place] = frozenset(driver.waiting)
            self._note_heard(name, place.workspace_id, driver.merges)
            await self._settle_batch(name, place, driver.tasks)
            if await self._add_queued(driver, name):
                await driver.ask(RunTasks())
            return "opened"

    def _note_heard(
        self, name: str, workspace_id: str, merges: Sequence[TaskMerged] | None
    ) -> None:
        if merges is None:
            self._unreadable_transcripts.add(name)
            self._retry()
            return
        self._unreadable_transcripts.discard(name)
        for merge in merges:
            self._note_merge(workspace_id, merge)

    async def _open(self, driver: Driver, name: str, hub: str) -> SessionPlace | None:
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
        place = SessionPlace(workspace_id=workspace_id, session=driver.viewed)
        self._hub_places.put(name, place)
        return place

    async def _add_queued(self, driver: Driver, name: str) -> bool:
        added = False
        while (added_next := await self._add_next(driver, name)) != "none":
            added = added or added_next == "added"
        return added

    async def _add_next(self, driver: Driver, name: str) -> _Added:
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
        batch = await self._find(name)
        if batch is None or batch.state == "stopped" or not batch.handoff_queue:
            return None
        return batch.handoff_queue[0]

    async def _settle_batch(
        self, name: str, place: SessionPlace, tasks: Sequence[TaskState]
    ) -> None:
        workspace_id = place.workspace_id
        unlanded = (
            None
            if name in self._unreadable_transcripts
            else {each.task_id for each in self._unmerged if each.workspace_id == workspace_id}
        )
        waiting = self._awaiting_merge.get(place, frozenset())
        change = partial(settle_handoffs, tasks=tasks, unlanded=unlanded, waiting=waiting)
        await self._batches.update(name, change)
        self._forget_merges(
            workspace_id,
            [task.id for task in tasks if settle_hub_task(task, unlanded, waiting) is not None],
        )

    async def _find(self, name: str) -> BatchSummary | None:
        batches = await self._batches.list_batches()
        return find_batch(batches, name)


def _is_open(event: Event) -> TypeGuard[SessionStateChanged]:
    return isinstance(event, SessionStateChanged) and event.active
