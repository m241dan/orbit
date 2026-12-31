from collections.abc import Awaitable, Callable, Collection, Coroutine, Iterable
from dataclasses import dataclass
from functools import partial
from typing import Any, Protocol

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.desk import AgentDesk, Agents
from orbit.agent.application.lanes import Background, SessionGate, StoppableRun
from orbit.agent.application.outcomes import Outcome, UserStop, run_task_to_end
from orbit.agent.application.role_workspace import RunTask, place_for
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.endings import STOPPED_BY_YOU
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.trees import NotTaken
from orbit.agent.domain.usage_limits import RuntimeStop, clears_outage
from orbit.execution import ignore_change
from orbit.execution.side_by_side import SideBySide
from orbit.protocol import BusyChanged, BusyLane, Event


class RuntimePauses(Protocol):
    def pause_for(self, stop: RuntimeStop, error: str) -> bool:
        """Pause ``stop``'s runtime for its failure with ``error``; returns whether that runtime is
        paused now."""
        ...

    def heard_from(self, runtime: str) -> None:
        """Note that an agent on ``runtime`` ended its run without finding its API not answering."""
        ...


def runtime_stop(agents: Agents, role: str, outcome: Outcome) -> RuntimeStop | None:
    runtime = agents.runtime(role)
    if outcome.status != "error" or runtime is None:
        return None
    failure = agents.launcher(role).failure(outcome.detail)
    return None if failure is None else RuntimeStop(runtime, failure, agents.word_runtime(runtime))


async def run_in_role_workspace(task_id: str, tasks: Tasks, desk: AgentDesk) -> Outcome:
    """How task ``task_id``'s run through a new agent ended, in its role's workspace; anything
    unexpected escapes."""
    role_name = tasks.board.get(task_id).task.role
    role = desk.agents.roles.get(role_name)
    where: Workspace = "checkout" if role is None else role.workspace
    run = AgentRun(task_id, tasks, None, desk).run
    task = RunTask(role_name, proofs=await desk.collect_carried_proofs(task_id))
    async with place_for(where, desk, task=task) as place:
        await desk.prepare_copy(role_name, place.root)
        return await run(NotTaken(), place.root, place=place)


@dataclass(frozen=True)
class LaneParts:
    desk: AgentDesk
    tasks: Tasks
    gate: SessionGate
    paused: Callable[[], str | None]
    post: Callable[[Event], None]
    pauses: RuntimePauses
    ready: Callable[[str], bool]


@dataclass(frozen=True)
class LaneWork:
    next_task: Callable[[Collection[str]], str | None]
    run: Callable[[str], Awaitable[object]]
    spent: Callable[[], set[str]] = set
    slots: int = 1


class LaneRunner:
    """A task whose agent hits its runtime's usage limit or finds its API not answering is left
    pending, to run again, and pauses that runtime. The user's :meth:`cancel` stops a task running,
    even before its agent's run begins, and the lane carries on with the others."""

    def __init__(
        self,
        lane: BusyLane,
        roles: Collection[str],
        parts: LaneParts,
        work: LaneWork | None = None,
        slots: int = 1,
    ) -> None:
        self.lane = lane
        self.roles = frozenset(roles)
        self._desk = parts.desk
        self._tasks = parts.tasks
        self._parts = parts
        self._work = work or LaneWork(self._next_in_lane, self.run_in_workspace, slots=slots)
        self._background = Background(lane, parts.desk.publish)
        self._background.ended = self._ended
        self._stopped: Callable[[], None] = ignore_change
        self._slots: SideBySide[str] | None = None
        self._shown_busy = False
        self._agents: dict[str, StoppableRun] = {}
        self._paused_runtimes: dict[str, str | None] = {}
        self._tasks_to_rerun: set[str] = set()

    @property
    def running(self) -> bool:
        return self._background.running

    @property
    def busy(self) -> bool:
        return self._shown_busy

    @property
    def current(self) -> str | None:
        return next(iter(self._agents), None) or self._next_task(self._work.spent())

    def on_stopped(self, stopped: Callable[[], None]) -> None:
        self._stopped = stopped

    def kick(self) -> None:
        if self._blocked():
            return
        if self._slots is not None:
            self._slots.wake()
        elif not self.running:
            self._background.start(self._run_tasks())

    def cancel(self, task_id: str | None = None) -> None:
        for running, agent in self._agents.items():
            if task_id in (None, running):
                agent.stop()

    async def stop(self) -> None:
        """Stop every task of the lane's running, and wait for them all to; they run again once
        kicked."""
        await self._background.stop()

    async def close(self) -> None:
        """Stop the lane's tasks running for good: a kick from now on runs none."""
        await self._background.close()

    async def alone(self, task_id: str, run: Callable[[], Coroutine[Any, Any, Outcome]]) -> Outcome:
        """How ``run`` ended, run as a task of its own that :meth:`cancel` cancels, even as it
        starts; anything unexpected escapes."""
        return await self._agents[task_id].run_alone(run())

    async def run_in_workspace(self, task_id: str) -> bool:
        """Run task ``task_id`` to its end through a new agent; returns whether it's left to run
        again, as :meth:`ran` says."""
        agent = partial(run_in_role_workspace, task_id, self._tasks, self._desk)
        run = partial(self.alone, task_id, agent)
        stop = UserStop(STOPPED_BY_YOU)
        outcome = await run_task_to_end(self._tasks, task_id, run, stop, self._desk.publish)
        return await self.ran(task_id, outcome)

    async def ran(self, task_id: str, outcome: Outcome) -> bool:
        """Whether task ``task_id``, which ended in ``outcome``, stopped at its runtime's usage
        limit or an outage: then it's left pending, to run again, and its runtime paused, or skipped
        while another is."""
        state = self._tasks.board.find(task_id)
        if state is None:
            return False
        stop = runtime_stop(self._desk.agents, state.task.role, outcome)
        if outcome.status != "cancelled" and clears_outage(stop):
            self._heard_from(state.task.role)
        if stop is None:
            return False
        await self._tasks.change_task(
            task_id, lambda board: board.set_status(task_id, "pending", self._tasks.now())
        )
        self._tasks_to_rerun.add(task_id)
        if not self._parts.pauses.pause_for(stop, outcome.detail):
            self._paused_runtimes[stop.runtime] = self._parts.paused()
        return True

    def _heard_from(self, role: str) -> None:
        runtime = self._desk.agents.runtime(role)
        if runtime is not None:
            self._parts.pauses.heard_from(runtime)

    def _blocked(self) -> bool:
        gate = self._parts.gate
        return gate.read_only() or gate.halted()

    def _next_task(self, tried: Collection[str]) -> str | None:
        return self._work.next_task({*tried, *self._on_paused_runtime(), *self._find_unready()})

    def _find_unready(self) -> set[str]:
        ready = self._parts.ready
        return {t.id for t in self._tasks.board.tasks if not ready(t.task.role)}

    def _on_paused_runtime(self) -> set[str]:
        paused = self._parts.paused()
        held = {runtime for runtime, under in self._paused_runtimes.items() if under == paused}
        if paused is not None:
            held.add(paused)
        agents = self._desk.agents
        return {t.id for t in self._tasks.board.tasks if agents.runtime(t.task.role) in held}

    def _show_busy(self, busy: bool) -> None:
        if busy != self._shown_busy:
            self._shown_busy = busy
            self._parts.post(BusyChanged(busy=busy, lane=self.lane))

    def _ended(self) -> None:
        if not self.running:
            self._show_busy(False)
        self._stopped()

    async def _run_tasks(self) -> None:
        tried = self._work.spent()
        self._paused_runtimes.clear()
        slots = self._slots = SideBySide(
            self._work.slots, partial(self._pick, tried), partial(self._run_task, tried)
        )
        try:
            await slots.run()
        finally:
            self._slots = None
            self._agents.clear()

    def _pick(self, tried: set[str]) -> str | None:
        task_id = None if self._blocked() else self._next_task(tried)
        if task_id is None:
            return None
        self._show_busy(True)
        tried.add(task_id)
        self._agents[task_id] = StoppableRun()
        return task_id

    async def _run_task(self, tried: set[str], task_id: str) -> None:
        try:
            await self._work.run(task_id)
        finally:
            self._agents.pop(task_id, None)
            tried.difference_update(self._tasks_to_rerun)
            self._tasks_to_rerun.clear()

    def _next_in_lane(self, tried: Collection[str]) -> str | None:
        return self._tasks.board.next_runnable(skip=tried, roles=self.roles)


class Kickable(Protocol):
    def kick(self) -> None: ...


class Lanes:
    def __init__(
        self,
        work: BusyLane,
        runners: Iterable[LaneRunner],
        conversing: Callable[[], Iterable[BusyLane]],
    ) -> None:
        self.work = work
        self._runners = {runner.lane: runner for runner in runners}
        self._conversing = conversing

    @property
    def names(self) -> tuple[BusyLane, ...]:
        return (self.work, *self._conversing(), *self._runners)

    @property
    def elsewhere(self) -> frozenset[str]:
        return frozenset(role for runner in self._runners.values() for role in runner.roles)

    def runner(self, lane: str) -> LaneRunner | None:
        return self._runners.get(lane)

    def of_role(self, role: str) -> LaneRunner | None:
        return next((r for r in self._runners.values() if role in r.roles), None)

    def busy(self) -> dict[BusyLane, bool]:
        return {lane: runner.busy for lane, runner in self._runners.items()}

    def kick(self) -> None:
        for runner in self._runners.values():
            runner.kick()

    def kick_for(self, role: str) -> None:
        runner = self.of_role(role)
        if runner is not None:
            runner.kick()
