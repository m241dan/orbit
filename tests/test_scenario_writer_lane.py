import asyncio
from datetime import UTC, datetime
from typing import Any

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenarios import Scenario
from orbit.protocol import (
    CODER,
    PLANNER,
    PLANNER_SCENARIO_AUTHOR,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    AcceptTask,
    AddTask,
    RunTasks,
    SendMessage,
    SetPlannerDepth,
    TaskSpec,
    TaskState,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROLES,
    Call,
    FakeTree,
    Script,
    ScriptedLauncher,
    board_of,
    chats,
    claims_done,
    events_until,
    idle,
    send,
    session_for,
    settled,
)
from tests.lane_fakes import WITH_SECURITY, audit
from tests.waiting import eventually

PLAN = "docs/plans/00113-feature-x.md"
SECRET = "zebra-quartz-marker"


class Held:
    """Agents' runs, each setting its ``started`` event once it has fetched its task, then
    waiting for its own gate before claiming its task done."""

    def __init__(self) -> None:
        self.started: dict[str, asyncio.Event] = {}
        self.gates: dict[str, asyncio.Event] = {}

    def script(self, name: str) -> Script:
        started = self.started.setdefault(name, asyncio.Event())
        gate = self.gates.setdefault(name, asyncio.Event())

        async def play(call: Call) -> TurnEndReason:
            await call("get_task")
            started.set()
            await gate.wait()
            await call("complete_task", summary="done")
            return "completed"

        return play

    async def until_started(self, name: str) -> None:
        await asyncio.wait_for(self.started[name].wait(), 5)

    def let(self, name: str) -> None:
        self.gates[name].set()


async def proposes_a_phase(call: Call) -> TurnEndReason:
    for title in ("Add the flag", "Document it"):
        await call("propose_task", title=title, prompt=f"Where: {PLAN}\n{SECRET}")
    return "completed"


async def proposes_one(call: Call) -> TurnEndReason:
    await call("propose_task", title="Test the flag", prompt=f"Where: {PLAN}")
    return "completed"


def writer_tasks(session: WorkspaceHost) -> list[TaskState]:
    return [state for state in board_of(session).tasks if state.task.role == SCENARIO_WRITER]


def writer_launches(launcher: ScriptedLauncher) -> int:
    return sum(launch.agent.role == SCENARIO_WRITER for launch in launcher.launches)


def planner_prompts(launcher: ScriptedLauncher) -> list[str]:
    return [launch.prompt for launch in launcher.launches if launch.agent.role == PLANNER]


async def plan_at_auto(session: WorkspaceHost) -> None:
    await send(session, SetPlannerDepth(depth="auto"))
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))


def with_writer(**fields: Any) -> dict[str, Role]:
    return {**ROLES, SCENARIO_WRITER: ROLES[SCENARIO_WRITER].model_copy(update=fields)}


async def test_an_accepted_phase_queues_one_writer_task_at_the_end_left_unarmed() -> None:
    session, _, launcher = session_for(claims_done, claims_done)
    launcher.planner_turns = [proposes_a_phase, chats]
    await plan_at_auto(session)
    await events_until(session, idle())
    await settled()
    tasks = board_of(session).tasks
    writer = tasks[-1]
    assert [state.task.role for state in tasks] == [CODER, CODER, SCENARIO_WRITER]
    assert (writer.origin, writer.status) == (SCENARIO_ORIGIN, "completed")
    assert writer.task.prompt.startswith("Write the hidden scenarios of phase 1\n")
    assert PLAN in writer.task.prompt
    assert "- 1: Add the flag\n- 2: Document it" in writer.task.prompt
    assert SECRET not in writer.task.prompt
    assert session._autopilot.state.goal.finished == 1
    await session.close()


RECORD = (
    "---\ntype: plan\ntitle: Fast flag requirements\n---\n\n1. The fast flag skips the slow pass."
)


def proposes_a_record_and_a_line(session: WorkspaceHost) -> Script:
    async def play(call: Call) -> TurnEndReason:
        await call("propose_task", title="Record the plan", prompt=f"{PLAN}:\n\n{RECORD}")
        await call("propose_task", title="Add the flag", prompt=f"Where: Plan: {PLAN}\n{SECRET}")
        line = Scenario(
            session_id="session-1",
            title="Fast skips",
            sentence="Given --fast, When it runs, Then the slow pass is skipped.",
            interface="orbit run --fast",
            needs=("2",),
            author=PLANNER_SCENARIO_AUTHOR,
            at=datetime(2026, 12, 28, tzinfo=UTC),
        )
        await session.scenarios.add(line)
        return "completed"

    return play


async def test_a_first_phase_writer_gets_the_unlanded_record_and_the_sessions_lines() -> None:
    session, _, launcher = session_for(claims_done, claims_done)
    launcher.planner_turns = [proposes_a_record_and_a_line(session), chats]
    await plan_at_auto(session)
    await events_until(session, idle())
    await settled()
    prompt = writer_tasks(session)[0].task.prompt
    assert RECORD in prompt
    assert "- S1: Fast skips: Given --fast" in prompt
    assert SECRET not in prompt
    listed = session.scenarios.find(1)
    assert listed is not None
    assert listed.scenario.listing == "listed"
    await session.close()


async def test_the_goal_arms_only_the_phases_own_tasks() -> None:
    held = Held()
    session, _, launcher = session_for(held.script("coder"), held.script("other"))
    launcher.writers = [held.script("writer")]
    launcher.planner_turns = [proposes_a_phase]
    await plan_at_auto(session)
    await held.until_started("writer")
    assert session._autopilot.state.goal.armed == ("1", "2")
    for name in ("coder", "other", "writer"):
        held.let(name)
    await events_until(session, idle())
    await session.close()


async def test_with_the_writer_disabled_an_accepted_phase_queues_no_writer() -> None:
    session, _, launcher = session_for(claims_done, claims_done, roles=with_writer(enabled=False))
    launcher.planner_turns = [proposes_a_phase, chats]
    await plan_at_auto(session)
    await events_until(session, idle())
    await settled()
    assert [state.task.role for state in board_of(session).tasks] == [CODER, CODER]
    await session.close()


async def test_drafts_accepted_by_hand_off_the_auto_depth_queue_no_writer() -> None:
    session, _, launcher = session_for(claims_done, claims_done)
    launcher.planner_turns = [proposes_a_phase]
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))
    await events_until(session, idle(PLANNER))
    for task_id in ("1", "2"):
        await send(session, AcceptTask(task_id=task_id))
    await send(session, RunTasks())
    await events_until(session, idle())
    await settled()
    assert [state.task.role for state in board_of(session).tasks] == [CODER, CODER]
    await session.close()


async def test_a_coder_lands_and_the_phase_ends_while_the_writer_still_runs() -> None:
    held = Held()
    session, _, launcher = session_for(claims_done)
    launcher.writers = [held.script("writer")]
    launcher.planner_turns = [proposes_one, chats]
    await plan_at_auto(session)
    await held.until_started("writer")
    await eventually(lambda: any("has finished." in p for p in planner_prompts(launcher)))
    coder, writer = board_of(session).tasks
    assert (coder.status, writer.status) == ("completed", "running")
    assert "Phase 1 has finished. Landed: Test the flag." in planner_prompts(launcher)[-1]
    held.let("writer")
    await events_until(session, idle())
    await session.close()


async def test_a_second_phase_queues_a_second_writer_run_after_the_first() -> None:
    held = Held()
    session, _, launcher = session_for(claims_done, claims_done)
    launcher.writers = [held.script("first"), held.script("second")]
    launcher.planner_turns = [proposes_one, proposes_one, chats]
    await plan_at_auto(session)
    await held.until_started("first")
    await eventually(lambda: len(writer_tasks(session)) == 2)
    await settled()
    assert [state.status for state in writer_tasks(session)] == ["running", "pending"]
    assert "phase 2" in writer_tasks(session)[1].task.prompt
    assert writer_launches(launcher) == 1
    held.let("first")
    await held.until_started("second")
    held.let("second")
    await events_until(session, idle())
    await session.close()


async def test_two_scenario_slots_run_two_writers_at_once_and_other_lanes_one() -> None:
    held = Held()
    session, _, launcher = session_for(
        held.script("audit 1"),
        held.script("audit 2"),
        roles=WITH_SECURITY,
        tree=FakeTree(),
        scenario_slots=2,
    )
    launcher.writers = [held.script("writer 1"), held.script("writer 2")]
    for _ in range(2):
        await send(session, AddTask(task=TaskSpec(prompt="Write.", role=SCENARIO_WRITER)))
        await send(session, AddTask(task=audit()))
    await held.until_started("writer 1")
    await held.until_started("writer 2")
    await held.until_started("audit 1")
    await settled()
    assert not held.started["audit 2"].is_set()
    for name in ("writer 1", "writer 2", "audit 1", "audit 2"):
        held.let(name)
    await eventually(lambda: {state.status for state in board_of(session).tasks} == {"completed"})
    await session.close()
