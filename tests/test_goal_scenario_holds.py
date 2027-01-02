import asyncio
from collections.abc import Collection
from dataclasses import dataclass, field, replace
from typing import Any

import pytest

from orbit.agent.application.autopilot import Autopilot
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import Reply
from orbit.agent.application.set_runs import SetResult
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.autopilot import (
    ENDED_GOAL,
    FINISHED_GOAL,
    AutoState,
    EndedTurn,
    FinishAnswer,
    Goal,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.scenarios import (
    WRITTEN_SCENARIO,
    ScenarioCommand,
    ScenarioStatus,
    StoredScenario,
    UnrecordedRunReason,
    UnrecordedRuns,
    record_scenario_run,
    retire_scenario,
)
from orbit.agent.domain.verification import SCENARIO_SET, CheckSet
from orbit.execution import ignore_awaited
from orbit.protocol import (
    APPROVED_SCENARIO,
    HANDLED,
    PLANNER,
    SCENARIO_FIX_ORIGIN,
    AcceptTask,
    AutoEnded,
    Disposition,
    Event,
    Notice,
    RunTasks,
    SendMessage,
    SetPlannerDepth,
    TaskSpec,
    TaskStatus,
    TurnEndReason,
)
from orbit.protocol.scenarios import STUCK_RUNS
from tests.agent_fakes import (
    Call,
    FakeStore,
    Script,
    Steps,
    agents_for,
    list_events_of,
    send,
    serve_workspace,
    session_for,
    settled,
    verified,
)
from tests.autopilot_fakes import autopilot_parts
from tests.scenario_helpers import SCENARIO
from tests.task_clocks import NOW
from tests.waiting import eventually


@dataclass
class FakeLane:
    running: bool = False
    paused: None = None


@dataclass
class Held:
    """An autopilot whose session holds ``scenarios``, the fixes each may take ``fix_cap``, and
    the ids of those a run is going for, ``running``; ``woken`` hears each planner wake-up."""

    board: TaskBoard = field(default_factory=TaskBoard)
    scenarios: list[StoredScenario] = field(default_factory=list)
    fix_cap: int = 3
    running: frozenset[int] = frozenset()
    announced: list[Event] = field(default_factory=list)
    woken: list[str] = field(default_factory=list)

    def autopilot(self) -> Autopilot:
        async def handle(command: AcceptTask | RunTasks, command_id: str) -> Disposition:
            if isinstance(command, AcceptTask):
                self.board.accept(command.task_id)
            return HANDLED

        async def post(event: Event) -> None:
            self.announced.append(event)

        parts = replace(
            autopilot_parts(self.board, handle, FakeLane(), post),
            carry_on=self.woken.append,
            announce=self.announced.append,
            scenarios=lambda: self.scenarios,
            fix_cap=lambda: self.fix_cap,
            running=lambda: self.running,
        )
        return Autopilot(parts)

    def notices(self) -> list[str]:
        return [event.message for event in list_events_of(Notice, self.announced)]


def approved(status: ScenarioStatus = "waiting", **fields: Any) -> StoredScenario:
    scenario = replace(
        SCENARIO, approval=APPROVED_SCENARIO, status=status, writing=WRITTEN_SCENARIO
    )
    return StoredScenario(1, replace(scenario, **fields))


async def finished_phase(held: Held, *statuses: TaskStatus) -> tuple[Autopilot, list[str]]:
    """An autopilot whose planner accepted a phase of tasks, one ending as each of ``statuses``,
    and marked the goal done; returns it and the ids of the tasks."""
    autopilot = held.autopilot()
    task_ids = [
        held.board.add_draft(TaskSpec(prompt=f"Task {n}\n\nDo it."), PLANNER)
        for n, _ in enumerate(statuses)
    ]
    await autopilot.turn_ended(EndedTurn(PLANNER, "completed", tuple(task_ids)))
    for task_id, status in zip(task_ids, statuses, strict=True):
        held.board.finish(task_id, status, NOW, "")
        if status == "completed":
            held.board.note_merge(task_id, "merged", "8e41c2a")
    autopilot.note_idle()
    await autopilot.turn_ended(EndedTurn(PLANNER, "completed", (), done="Built."))
    return autopilot, task_ids


async def test_a_goal_whose_approved_scenario_fails_ends_once_its_fix_lands_and_it_passes() -> None:
    held = Held()
    autopilot, (task_id,) = await finished_phase(held, "completed")
    held.scenarios = [approved("failing", needs=(task_id,), fix_attempts=1)]
    autopilot.note_idle()
    assert list_events_of(AutoEnded, held.announced) == []
    held.scenarios = [approved("passing", needs=(task_id,), fix_attempts=1)]
    autopilot.note_idle()
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="done", phases=1, summary="Built.")
    ]
    assert len(held.woken) == 1
    assert autopilot.state.goal == ENDED_GOAL


async def test_a_goal_with_no_scenarios_ends_at_idle_as_before() -> None:
    held = Held()
    autopilot, _ = await finished_phase(held, "completed")
    autopilot.note_idle()
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="done", phases=1, summary="Built.")
    ]


async def test_a_scenario_out_of_fixes_stops_auto_and_tells_the_owner_why() -> None:
    held = Held(fix_cap=2)
    autopilot, (task_id,) = await finished_phase(held, "completed")
    held.scenarios = [approved("failing", needs=(task_id,), fix_attempts=2)]
    autopilot.note_idle()
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="scenarios_stuck", phases=1, summary="")
    ]
    assert held.notices()[-1] == (
        "Auto stopped: approved scenarios can't pass: S1 (A late login is refused) still fails"
        " after 2 fixes. Send a message to carry on."
    )
    assert autopilot.state.goal == Goal(finished=1, delivered=(task_id,), hold="ended")


async def test_a_scenario_a_run_is_going_for_holds_the_goal_open_without_stopping_it() -> None:
    held = Held(running=frozenset({1}))
    autopilot, (task_id,) = await finished_phase(held, "completed")
    held.scenarios = [approved(needs=(task_id,), write_attempts=3)]
    autopilot.note_idle()
    assert list_events_of(AutoEnded, held.announced) == []
    held.running = frozenset()
    autopilot.note_scenarios()
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="scenarios_stuck", phases=1, summary="")
    ]


@pytest.mark.parametrize("reason", ["killed", "unprepared"])
async def test_a_scenario_whose_runs_gave_no_result_stuck_runs_times_stops_the_held_goal(
    reason: UnrecordedRunReason,
) -> None:
    held = Held(running=frozenset({1}))
    autopilot, (task_id,) = await finished_phase(held, "completed")
    held.scenarios = [approved(needs=(task_id,))]
    autopilot.note_scenarios()
    assert list_events_of(AutoEnded, held.announced) == []
    held.running = frozenset()
    held.scenarios = [approved(needs=(task_id,), unrecorded=UnrecordedRuns(3, NOW, reason))]
    autopilot.note_scenarios()
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="scenarios_stuck", phases=1, summary="")
    ]
    assert held.notices()[-1] == (
        "Auto stopped: approved scenarios can't pass: S1 (A late login is refused) gave no"
        " result in its last 3 runs. Send a message to carry on."
    )


async def test_a_scenario_whose_runs_gave_no_result_fewer_times_holds_the_goal_open() -> None:
    held = Held()
    autopilot, (task_id,) = await finished_phase(held, "completed")
    held.scenarios = [approved(needs=(task_id,), unrecorded=UnrecordedRuns(2, NOW, "killed"))]
    autopilot.note_scenarios()
    assert list_events_of(AutoEnded, held.announced) == []


async def test_a_held_goals_scenario_whose_failure_is_confirmed_waits_for_its_arbiter() -> None:
    held = Held(running=frozenset({1}))
    autopilot, (task_id,) = await finished_phase(held, "completed")
    held.scenarios = [approved(needs=(task_id,))]
    autopilot.note_scenarios()
    held.scenarios = [approved("failing", needs=(task_id,), fix_attempts=0)]
    held.running = frozenset()
    autopilot.note_scenarios()
    assert list_events_of(AutoEnded, held.announced) == []


async def test_a_held_goals_scenario_reopened_as_its_fix_lands_waits_for_its_rerun() -> None:
    held = Held()
    autopilot, (task_id,) = await finished_phase(held, "completed")
    held.scenarios = [approved("failing", needs=(task_id,), fix_attempts=1)]
    autopilot.note_scenarios()
    held.scenarios = [approved(needs=(task_id,), fix_attempts=1)]
    autopilot.note_scenarios()
    assert list_events_of(AutoEnded, held.announced) == []
    held.scenarios = [approved("passing", needs=(task_id,), fix_attempts=1)]
    autopilot.note_scenarios()
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="done", phases=1, summary="Built.")
    ]


async def test_a_killed_run_with_another_due_waits_for_it_and_ends_the_goal_as_it_passes() -> None:
    held = Held(running=frozenset({1}))
    autopilot, (task_id,) = await finished_phase(held, "completed")
    held.scenarios = [approved(needs=(task_id,), unrecorded=UnrecordedRuns(3, NOW, "killed"))]
    autopilot.note_scenarios()
    assert list_events_of(AutoEnded, held.announced) == []
    held.scenarios = [approved("passing", needs=(task_id,))]
    held.running = frozenset()
    autopilot.note_scenarios()
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="done", phases=1, summary="Built.")
    ]


async def test_hearing_of_scenarios_wakes_nothing_while_the_goal_isnt_done() -> None:
    held = Held()
    autopilot = held.autopilot()
    task_id = held.board.add_draft(TaskSpec(prompt="Task\n\nDo it."), PLANNER)
    await autopilot.turn_ended(EndedTurn(PLANNER, "completed", (task_id,)))
    held.board.finish(task_id, "completed", NOW, "")
    autopilot.note_scenarios()
    assert held.woken == []


async def test_finishing_answers_from_the_tasks_the_goal_delivered() -> None:
    held = Held()
    autopilot, (task_id,) = await finished_phase(held, "gave_up")
    held.scenarios = [approved(needs=(task_id,))]
    assert autopilot.answer_finish_goal() == FinishAnswer(
        f"S1 covers task {task_id}, which didn't land; deal with that task before finishing the"
        " goal.",
        "refused",
    )


async def test_a_draft_of_the_done_turn_that_fails_under_a_scenario_stops_auto() -> None:
    held = Held()
    autopilot = held.autopilot()
    draft = held.board.add_draft(TaskSpec(prompt="Task 5\n\nDo it."), PLANNER)
    held.scenarios = [approved(needs=(draft,))]
    assert autopilot.answer_finish_goal() == FINISHED_GOAL
    await autopilot.turn_ended(EndedTurn(PLANNER, "completed", (draft,), done="Built."))
    held.board.finish(draft, "error", NOW, "")
    autopilot.note_idle()
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="scenarios_stuck", phases=1, summary="")
    ]
    assert held.notices()[-1] == (
        f"Auto stopped: approved scenarios can't pass: S1 (A late login is refused) covers task"
        f" {draft}, which didn't land. Send a message to carry on."
    )


def finishes(replies: list[Reply]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        replies.append(await call("finish_goal", summary="Built."))
        return "completed"

    return script


class GatedReads(FakeStore):
    """A store whose reads of scenario commands wait for ``gate``, with ``reading`` set once
    one does."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.reading = asyncio.Event()

    async def read_scenario_commands(
        self, scenario_ids: Collection[int]
    ) -> tuple[ScenarioCommand, ...]:
        self.reading.set()
        await asyncio.wait_for(self.gate.wait(), 5)
        return await super().read_scenario_commands(scenario_ids)


async def host_with_goal(
    *scripts: Script,
    status: TaskStatus = "completed",
    fallback_fixes: int = 3,
    store: FakeStore | None = None,
    **options: Any,
) -> tuple[WorkspaceHost, str]:
    checking = verified(Steps(), fallback_fixes=fallback_fixes)
    host, _, launcher = session_for(store=store or FakeStore(), verification=checking, **options)
    launcher.planner_turns = list(scripts)
    host.start_background()
    await send(host, SetPlannerDepth(depth="auto"))
    await eventually(lambda: host._settings.depth_in_effect == "auto")
    task_id = host._board.add_draft(TaskSpec(prompt="Add it\n\nDo it."), PLANNER)
    host._board.accept(task_id)
    host._board.finish(task_id, status, NOW, "")
    if status == "completed":
        host._board.note_merge(task_id, "merged", "8e41c2a")
    host._autopilot.restore(AutoState(Goal(delivered=(task_id,))))
    return host, task_id


async def add_approved(host: WorkspaceHost, task_id: str, **fields: Any) -> StoredScenario:
    scenario = replace(
        SCENARIO, session_id="session-1", needs=(task_id,), approval=APPROVED_SCENARIO
    )
    added = await host.scenarios.add(replace(scenario, writing=WRITTEN_SCENARIO, **fields))
    assert isinstance(added, StoredScenario)
    return added


async def test_finish_goal_while_a_scenario_covers_a_task_that_failed_is_refused() -> None:
    replies: list[Reply] = []
    host, task_id = await host_with_goal(finishes(replies), status="gave_up")
    await add_approved(host, task_id)
    await send(host, SendMessage(agent=PLANNER, text="Finish it."))
    await eventually(lambda: len(replies) == 1)
    await settled()
    refusal = (
        f"S1 covers task {task_id}, which didn't land; deal with that task before finishing the"
        " goal."
    )
    assert replies == [Reply(refusal, is_error=True)]
    assert host._autopilot.state.goal.summary is None
    await host.close()


async def test_a_held_goal_ends_as_its_scenario_passes_without_another_planner_turn() -> None:
    replies: list[Reply] = []
    host, task_id = await host_with_goal(finishes(replies))
    added = await add_approved(host, task_id)
    await send(host, SendMessage(agent=PLANNER, text="Finish it."))
    await eventually(lambda: host._autopilot.state.goal.summary == "Built.")
    assert replies == [
        Reply(
            "Marked the goal done. Orbit keeps it open until these approved scenarios pass:"
            " S1 (A late login is refused)."
        )
    ]
    host._autopilot.note_idle()
    assert host._autopilot.state.goal.summary == "Built."
    await host.scenarios.change(added.id, lambda stored: record_scenario_run(stored, "passed"))
    assert host._autopilot.state.goal == ENDED_GOAL
    await host.close()


async def test_the_end_of_a_scenarios_run_decides_the_held_goal_afresh() -> None:
    host, task_id = await host_with_goal()
    await add_approved(host, task_id, write_attempts=3)
    host._autopilot.restore(AutoState(Goal(summary="Built.", delivered=(task_id,))))
    host._autopilot.note_run()
    await host._hear_set_ended(SetResult(CheckSet(SCENARIO_SET, ()), "c1", "landed"))
    assert host._autopilot.state.goal == Goal(delivered=(task_id,), hold="ended")
    await host.close()


async def test_the_host_stops_a_held_goal_once_its_scenarios_run_cant_be_prepared() -> None:
    host, task_id = await host_with_goal(clock=lambda: NOW)
    host._board.note_merge(task_id, "merged", "8e41c2a")
    added = await add_approved(host, task_id)
    host._autopilot.restore(AutoState(Goal(summary="Built.", delivered=(task_id,))))
    host._autopilot.note_run()
    assert host._scenario_runs.fire("scenarios") is True
    await eventually(lambda: host._autopilot.state.goal == Goal(delivered=(task_id,), hold="ended"))
    found = host.scenarios.find(added.id)
    assert found is not None
    assert found.scenario.unrecorded == UnrecordedRuns(STUCK_RUNS, NOW, "unprepared")
    assert replace(found.scenario, unrecorded=None) == added.scenario
    await host.close()


async def test_the_host_holds_a_goal_open_as_a_scenarios_fix_lands_before_its_rerun() -> None:
    host, task_id = await host_with_goal()
    added = await add_approved(host, task_id, status="failing", fix_attempts=1)
    fix = TaskSpec(prompt=f"Make S{added.id}'s behaviour hold: A late login is refused\n\nFix.")
    fix_id = host._board.add_triggered(fix, SCENARIO_FIX_ORIGIN)
    host._board.finish(fix_id, "completed", NOW, "")
    host._autopilot.restore(AutoState(Goal(summary="Built.", delivered=(task_id,))))
    host._autopilot.note_run()
    fixed = host._board.find(fix_id)
    assert fixed is not None
    await host._judging.hear_landed(fixed)
    stored = host.scenarios.find(added.id)
    assert stored is not None and stored.scenario.status == "waiting"
    assert host._autopilot.state.goal == Goal(summary="Built.", delivered=(task_id,))
    await host.close()


async def test_the_hosts_held_goal_stops_at_the_fix_cap_of_its_verification_setting() -> None:
    host, task_id = await host_with_goal(fallback_fixes=2)
    added = await add_approved(host, task_id, fix_attempts=2)
    host._autopilot.restore(AutoState(Goal(summary="Built.", delivered=(task_id,))))
    host._autopilot.note_run()
    await host.scenarios.change(added.id, lambda stored: record_scenario_run(stored, "failed"))
    assert host._autopilot.state.goal == Goal(delivered=(task_id,), hold="ended")
    await host.close()


async def test_the_host_holds_a_capped_goal_open_while_a_scenarios_run_for_it_is_going() -> None:
    store = GatedReads()
    host, task_id = await host_with_goal(store=store)
    host._board.note_merge(task_id, "merged", "8e41c2a")
    added = await add_approved(host, task_id, write_attempts=3)
    host._autopilot.restore(AutoState(Goal(summary="Built.", delivered=(task_id,))))
    host._autopilot.note_run()
    assert host._scenario_runs.fire("scenarios") is True
    await asyncio.wait_for(store.reading.wait(), 5)
    host._autopilot.note_scenarios()
    host._autopilot.note_idle()
    assert host._autopilot.state.goal == Goal(summary="Built.", delivered=(task_id,))
    store.scenario_read_failure = f"Couldn't read the scenario S{added.id}"
    store.gate.set()
    await eventually(lambda: host._scenario_runs.running == frozenset())
    host._autopilot.note_scenarios()
    assert host._autopilot.state.goal == Goal(delivered=(task_id,), hold="ended")
    await host.close()


async def test_the_scenarios_change_hook_ends_a_goal_held_open_once_its_scenario_passes() -> None:
    host, task_id = await host_with_goal()
    added = await add_approved(host, task_id, status="passing")
    host._autopilot.restore(AutoState(Goal(summary="Built.", delivered=(task_id,))))
    host._autopilot.note_run()
    host.scenarios.changed(added)
    assert host._autopilot.state.goal == ENDED_GOAL
    await host.close()


def test_a_desk_no_host_wired_marks_a_finished_goal_done_as_before() -> None:
    agents, _ = agents_for()
    desk = AgentDesk(agents, ignore_awaited, workspace=serve_workspace())
    assert desk.answer_finish_goal() == FINISHED_GOAL


async def test_a_held_goals_scenario_retired_no_longer_holds_it_open() -> None:
    held = Held()
    autopilot, (task_id,) = await finished_phase(held, "completed")
    held.scenarios = [approved("failing", needs=(task_id,), fix_attempts=1)]
    autopilot.note_scenarios()
    assert list_events_of(AutoEnded, held.announced) == []
    held.scenarios = [retire_scenario(held.scenarios[0])]
    autopilot.note_scenarios()
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="done", phases=1, summary="Built.")
    ]
