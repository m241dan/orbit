"""The cap on check runs going at once across the workspaces a control plane serves: a task's
verification and an agent's ``run_check`` wait their turn, say where, and leave the line when
the run is cancelled."""

import asyncio

from orbit.agent import ControlPlane, HostParts, Verification, WorkspaceHost
from orbit.agent.application.connection import SessionConnection
from orbit.agent.domain.activity import CheckPlace
from orbit.protocol import (
    Activity,
    AddTask,
    CancelTurn,
    RunTasks,
    SessionStateChanged,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import STEP, Call, Script, Steps, agents_for, board_of, claims_done
from tests.connection_helpers import joined, say, taken
from tests.plane_fakes import idle, payloads
from tests.waiting import eventually


def checked_workspace(name: str, steps: Steps, *scripts: Script) -> WorkspaceHost:
    """The host of the workspace ``name``, whose tasks run through agents playing ``scripts``
    and are verified by ``STEP``, played by ``steps``."""
    agents, _ = agents_for(
        *scripts, root=f"/src/{name}", tokens=f"{name}-token", task_checks=(STEP,)
    )
    return WorkspaceHost(
        HostParts(
            agents=agents,
            workspace=f"/src/{name}",
            workspace_id=name,
            new_id=lambda: f"{name}-1",
            verification=Verification(steps),
        )
    )


def gated(*results: bool) -> tuple[Steps, asyncio.Event]:
    """Steps playing ``results`` that wait at their gate, and the gate, closed until it's set."""
    steps = Steps(*results)
    gate = asyncio.Event()
    steps.gate = gate
    return steps, gate


def capped(limit: int, *hosts: WorkspaceHost) -> ControlPlane:
    """A control plane serving ``hosts``, running at most ``limit`` check runs at once."""
    plane = ControlPlane(hosts)
    plane.cap_checks(limit)
    return plane


async def runs(connection: SessionConnection) -> None:
    """Have ``connection``'s workspace queue a task and run it."""
    await say(connection, "add", AddTask(task=TaskSpec(prompt="Add a flag.")))
    await say(connection, "run", RunTasks())


def states(connection: SessionConnection, session: str) -> list[SessionStateChanged]:
    """The states of ``session`` sent to ``connection`` since last taken."""
    return [
        event
        for event in payloads(taken(connection))
        if isinstance(event, SessionStateChanged) and event.session == session
    ]


async def checks_first(call: Call) -> TurnEndReason:
    """Fetches the task, runs ``STEP`` on its own, then claims the task done."""
    await call("get_task")
    await call("run_check", step=STEP.name)
    await call("complete_task", summary="done")
    return "completed"


def waits_first(host: WorkspaceHost) -> bool:
    """Whether ``host``'s session's checks wait first in line, for its first task."""
    task_id = board_of(host).tasks[0].id
    return host.activity.waiting_for_checks == (CheckPlace(task_id, 1),)


def waiting_first(host: WorkspaceHost) -> Activity:
    """The wait told while ``host``'s first task's checks wait first in line, behind one."""
    task_id = board_of(host).tasks[0].id
    return Activity(kind="waiting_for_checks", task_id=task_id, position=1, busy=1)


async def verifying_in_a(plane: ControlPlane, a: WorkspaceHost) -> SessionConnection:
    """Run a task in ``a`` until its verification holds the only check run's slot."""
    in_a = await joined(plane, host=a)
    await runs(in_a)
    await eventually(lambda: plane.checks_running == 1)
    return in_a


async def test_one_workspaces_verification_waits_for_anothers_then_runs() -> None:
    a_steps, gate = gated(True)
    b_steps = Steps(True)
    a = checked_workspace("a", a_steps, claims_done)
    b = checked_workspace("b", b_steps, claims_done)
    plane = capped(1, a, b)
    in_a = await verifying_in_a(plane, a)
    in_b = await joined(plane, host=b)
    taken(in_b)
    await runs(in_b)
    await eventually(lambda: waits_first(b))

    assert waiting_first(b) in states(in_b, "b-1")[-1].activity
    assert b_steps.runs == []
    gate.set()
    await asyncio.wait_for(idle(in_b), 5)
    assert b_steps.runs == [STEP.name]
    assert waiting_first(b) not in states(in_b, "b-1")[-1].activity
    assert [state.status for state in board_of(b).tasks] == ["completed"]
    await asyncio.wait_for(idle(in_a), 5)
    assert plane.checks_running == 0
    await plane.close()


async def test_an_agents_run_check_waits_behind_a_verification_then_runs() -> None:
    a_steps, gate = gated(True)
    b_steps = Steps(True, True)
    a = checked_workspace("a", a_steps, claims_done)
    b = checked_workspace("b", b_steps, checks_first)
    plane = capped(1, a, b)
    in_a = await verifying_in_a(plane, a)
    in_b = await joined(plane, host=b)
    await runs(in_b)
    await eventually(lambda: waits_first(b))

    assert b_steps.runs == []
    gate.set()
    await asyncio.wait_for(idle(in_b), 5)
    assert b_steps.runs == [STEP.name, STEP.name]
    await asyncio.wait_for(idle(in_a), 5)
    assert plane.checks_running == 0
    await plane.close()


async def test_cancelling_a_task_waiting_for_a_check_slot_frees_its_place_and_runs_no_step() -> (
    None
):
    a_steps, gate = gated(True)
    b_steps = Steps(True)
    a = checked_workspace("a", a_steps, claims_done)
    b = checked_workspace("b", b_steps, claims_done)
    plane = capped(1, a, b)
    in_a = await verifying_in_a(plane, a)
    in_b = await joined(plane, host=b)
    await runs(in_b)
    await eventually(lambda: waits_first(b))
    await say(in_b, "cancel", CancelTurn())
    await asyncio.wait_for(idle(in_b), 5)

    assert b.check_slots.waiting == 0
    assert b.activity.waiting_for_checks == ()
    gate.set()
    await asyncio.wait_for(idle(in_a), 5)
    assert b_steps.runs == []
    assert plane.checks_running == 0
    await plane.close()


async def test_no_cap_never_waits() -> None:
    a_steps, gate = gated(True)
    b_steps = Steps(True)
    a = checked_workspace("a", a_steps, claims_done)
    b = checked_workspace("b", b_steps, claims_done)
    plane = capped(0, a, b)
    in_a = await verifying_in_a(plane, a)
    in_b = await joined(plane, host=b)
    await runs(in_b)
    await asyncio.wait_for(idle(in_b), 5)

    assert b_steps.runs == [STEP.name]
    gate.set()
    await asyncio.wait_for(idle(in_a), 5)
    await plane.close()


async def test_removing_a_workspace_drops_its_place_in_line() -> None:
    a_steps, gate = gated(True)
    b_steps = Steps(True)
    a = checked_workspace("a", a_steps, claims_done)
    b = checked_workspace("b", b_steps, claims_done)
    plane = capped(1, a, b)
    in_a = await verifying_in_a(plane, a)
    in_b = await joined(plane, host=b)
    await runs(in_b)
    await eventually(lambda: waits_first(b))
    b.check_slots.drop("b")

    await asyncio.wait_for(idle(in_b), 5)
    assert b_steps.runs == []
    gate.set()
    await asyncio.wait_for(idle(in_a), 5)
    assert plane.checks_running == 0
    await plane.close()
