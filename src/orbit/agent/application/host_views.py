from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePath
from typing import Protocol

from orbit.agent.application.lane_runner import Lanes
from orbit.agent.application.outbox import PairsRead, Shown, Transcript
from orbit.agent.application.settings import SessionSettings
from orbit.agent.application.views import WorkspaceView
from orbit.agent.domain.activity import Activity, CheckPlace
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.catalog import agent_entries, mapped_skills, workspace_entry
from orbit.agent.domain.memory import MemoryWait
from orbit.agent.domain.role_spend import RoleSpend
from orbit.agent.domain.roles import Role
from orbit.agent.domain.skills import SkillMapping
from orbit.agent.domain.verification import StepProgress
from orbit.protocol import (
    AgentEntry,
    ApprovalRequested,
    BusyLane,
    ReviewStatus,
    RunningAgent,
    ScenarioChanged,
    SessionStateChanged,
    SessionSummary,
    Snapshot,
    ToolCallHeld,
    VerificationChanged,
    WorkspaceEntry,
)


class Turns(Protocol):
    @property
    def running(self) -> bool: ...


class Work(Protocol):
    @property
    def current(self) -> str | None: ...

    @property
    def waiting_for_coder(self) -> int | None: ...

    @property
    def coders_busy(self) -> int | None: ...


class CheckWait(Protocol):
    @property
    def places(self) -> tuple[CheckPlace, ...]: ...

    @property
    def busy(self) -> int: ...


class MemoryWaits(Protocol):
    @property
    def waits(self) -> tuple[MemoryWait, ...]: ...


class Reviews(Protocol):
    @property
    def running(self) -> bool: ...

    @property
    def reviewing(self) -> tuple[str, ...] | None: ...

    @property
    def task(self) -> str | None: ...

    @property
    def status(self) -> ReviewStatus: ...


class Runner(Protocol):
    @property
    def running(self) -> bool: ...

    @property
    def current(self) -> str | None: ...


class Seats(Protocol):
    @property
    def names(self) -> tuple[str, ...]: ...

    @property
    def answering(self) -> tuple[str, ...]: ...

    @property
    def approvals(self) -> tuple[ApprovalRequested, ...]: ...

    def busy(self) -> dict[BusyLane, bool]: ...


class SetPanels(Protocol):
    @property
    def panel(self) -> VerificationChanged | None: ...

    @property
    def agents(self) -> tuple[RunningAgent, ...]: ...


class Switched(Protocol):
    @property
    def spend(self) -> RoleSpend: ...

    def summary(self, last_active: datetime | None) -> SessionSummary: ...


class Verifying(Protocol):
    @property
    def progress(self) -> StepProgress: ...


class Launching(Protocol):
    @property
    def running(self) -> tuple[RunningAgent, ...]: ...


class States(Protocol):
    def current(self, *, joining: bool = False) -> dict[str, SessionStateChanged]: ...

    def of(self, session_id: str) -> SessionStateChanged: ...


class HeldCalls(Protocol):
    @property
    def waiting(self) -> tuple[ToolCallHeld, ...]: ...


class Snapshotting(Protocol):
    async def read_pairs(self) -> PairsRead: ...

    def read_workspace(self) -> WorkspaceView: ...


class Roster(Protocol):
    @property
    def roles(self) -> Mapping[str, Role]: ...

    @property
    def personal(self) -> frozenset[str]: ...

    @property
    def usage_unknown(self) -> frozenset[str]: ...

    @property
    def skill_mappings(self) -> tuple[SkillMapping, ...]: ...


@dataclass(frozen=True)
class ActivityParts:
    turns: Turns
    work: Work
    lane: Reviews | None
    runners: Sequence[Runner]
    seats: Seats
    checks: CheckWait | None = None
    memory: MemoryWaits | None = None


class SessionActivity:
    def __init__(self, parts: ActivityParts) -> None:
        self._parts = parts

    def now(self) -> Activity:
        parts = self._parts
        task_id, waiting, busy = self._work_activity()
        checks_waiting, checks_busy = self._read_checks_activity()
        return Activity(
            tasks=parts.turns.running,
            review=parts.lane is not None and parts.lane.running,
            answering=parts.seats.answering,
            task_id=task_id,
            reviewing=parts.lane.reviewing if parts.lane else None,
            waiting_for_coder=waiting,
            coders_busy=busy,
            waiting_for_checks=checks_waiting,
            checks_busy=checks_busy,
            lane_tasks=self._lane_tasks(),
            waiting_for_memory=() if parts.memory is None else parts.memory.waits,
        )

    def _lane_tasks(self) -> tuple[str, ...]:
        parts = self._parts
        review = parts.lane.task if parts.lane else None
        running = (runner.current for runner in parts.runners if runner.running)
        return tuple(task for task in (review, *running) if task is not None)

    def _read_checks_activity(self) -> tuple[tuple[CheckPlace, ...], int | None]:
        checks = self._parts.checks
        places = () if checks is None else checks.places
        if checks is None or not places:
            return (), None
        return places, checks.busy

    def _work_activity(self) -> tuple[str | None, int | None, int | None]:
        work = self._parts.work
        return work.current, work.waiting_for_coder, work.coders_busy


@dataclass(frozen=True)
class SnapshotParts:
    session: Callable[[], str]
    transcript: Callable[[str], Awaitable[Transcript]]
    switcher: Switched
    settings: SessionSettings
    seats: Seats
    board: TaskBoard
    turns: Turns
    lanes: Lanes
    lane: Reviews | None
    verifier: Verifying
    desk: Launching
    states: States
    views: Snapshotting
    tool_calls: HeldCalls
    scenarios: Callable[[], tuple[ScenarioChanged, ...]]
    background_test_agents: Callable[[], tuple[RunningAgent, ...]]
    sets: SetPanels | None = None


class SessionSnapshots:
    def __init__(self, parts: SnapshotParts) -> None:
        self._parts = parts

    async def snapshot(self, last_active: datetime | None = None) -> Shown:
        parts = self._parts
        pairs = await parts.views.read_pairs()
        transcript = await parts.transcript(parts.session())
        panel = self._panel_shown()
        state = parts.states.of(parts.session())
        workspace = parts.views.read_workspace()
        snapshot = Snapshot(
            session=parts.switcher.summary(last_active),
            settings=parts.settings.current,
            role_settings={role: parts.settings.of(role) for role in parts.seats.names},
            planner_depth=parts.settings.depth,
            planner_depth_in_effect=parts.settings.depth_in_effect,
            planner_depth_default=parts.settings.depth_default,
            busy=self._busy(),
            tasks=parts.board.tasks,
            steps=panel.steps,
            steps_title=panel.title,
            steps_output=panel.output,
            review=parts.lane.status if parts.lane else None,
            agents=self._running_agents(),
            approvals=parts.seats.approvals,
            tool_calls=parts.tool_calls.waiting,
            transcript=transcript.events,
            transcript_unread=transcript.unread,
            viewers=state.viewers,
            role_spent=parts.switcher.spend.by_role,
            caused_spent=parts.switcher.spend.caused,
            merge_holds=state.merge_holds,
            waiting_to_merge=state.waiting_to_merge,
            model_choices=workspace.model_choices,
            model_ids=workspace.model_ids,
            storage_halt=workspace.storage_halt,
            read_only=workspace.read_only,
            ownership_offered=workspace.ownership_offered,
            open_session=workspace.open_session,
            habitat=workspace.habitat,
            pairs=pairs.pairs,
            scenarios=parts.scenarios(),
        )
        return Shown(snapshot, transcript.error, pairs.error)

    def _busy(self) -> dict[BusyLane, bool]:
        parts = self._parts
        work = {parts.lanes.work: parts.turns.running}
        return work | parts.seats.busy() | parts.lanes.busy()

    def _panel_shown(self) -> VerificationChanged:
        parts = self._parts
        shown = parts.sets.panel if parts.sets else None
        if shown is not None:
            return shown
        return VerificationChanged(steps=parts.verifier.progress.steps)

    def _running_agents(self) -> tuple[RunningAgent, ...]:
        parts = self._parts
        checks = parts.sets.agents if parts.sets else ()
        return (*checks, *parts.background_test_agents(), *parts.desk.running)


def _workspace_label(workspace: str | None) -> str | None:
    return PurePath(workspace).name if workspace else None


@dataclass(frozen=True)
class EntryParts:
    workspace_id: str
    workspace: str | None
    managed: bool
    read_only: Callable[[], bool]
    states: States
    agents: Callable[[], Roster]
    seats: Seats


class CatalogEntries:
    def __init__(self, parts: EntryParts) -> None:
        self._parts = parts

    def entry(self, sessions: tuple[SessionSummary, ...]) -> WorkspaceEntry:
        parts = self._parts
        live = parts.states.current(joining=True).values()
        workspace = (parts.workspace_id, _workspace_label(parts.workspace), parts.workspace)
        entry = workspace_entry(
            workspace,
            sessions,
            read_only=parts.read_only(),
            managed=parts.managed,
            live=live,
        )
        agents = self._parts.agents()
        mapped = mapped_skills(agents.skill_mappings)
        return entry.model_copy(update={"agents": self._agents(agents), "mapped_skills": mapped})

    def _agents(self, agents: Roster) -> tuple[AgentEntry, ...]:
        seats = self._parts.seats.names
        return agent_entries(agents.roles, seats, agents.personal, agents.usage_unknown)
