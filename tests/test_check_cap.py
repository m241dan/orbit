import asyncio
import itertools
from typing import Any

from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane
from orbit.agent.application.verifier import Verification
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.activity import CheckPlace
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet, VerificationStep
from orbit.protocol import (
    OVERVIEW,
    Activity,
    AddTask,
    CancelTurn,
    FireTrigger,
    NewSession,
    RunTasks,
    SessionStateChanged,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import (
    PLANE_PARTS,
    STEP,
    TRIGGERS,
    Call,
    FakeTree,
    Script,
    Steps,
    board_of,
    build_host,
    claims_done,
)
from tests.connection_helpers import joined, say, taken
from tests.plane_fakes import checks_running, idle, payloads
from tests.waiting import eventually


def checked_workspace(name: str, steps: Steps, *scripts: Script, **options: Any) -> WorkspaceHost:
    ids = itertools.count(1)
    parts = {
        "workspace": f"/src/{name}",
        "workspace_id": name,
        "new_id": lambda: f"{name}-{next(ids)}",
        "verification": Verification(steps),
    }
    host, _ = build_host(
        *scripts,
        root=f"/src/{name}",
        tokens=f"{name}-token",
        task_checks=(STEP,),
        parts=parts,
        **options,
    )
    return host


def gated(*results: bool) -> tuple[Steps, asyncio.Event]:
    """Steps playing ``results`` that wait at their gate, and the gate, closed until it's set."""
    steps = Steps(*results)
    gate = asyncio.Event()
    steps.gate = gate
    return steps, gate


def capped(limit: int, *hosts: WorkspaceHost) -> ControlPlane:
    plane = ControlPlane(hosts, parts=PLANE_PARTS)
    plane.cap_checks(limit)
    return plane


async def runs(connection: SessionConnection) -> None:
    await say(connection, "add", AddTask(task=TaskSpec(prompt="Add a flag.")))
    await say(connection, "run", RunTasks())


def states(connection: SessionConnection, session: str) -> list[SessionStateChanged]:
    return [
        event
        for event in payloads(taken(connection))
        if isinstance(event, SessionStateChanged) and event.session == session
    ]


async def checks_first(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("run_check", step=STEP.name)
    await call("complete_task", summary="done")
    return "completed"


def waits_first(host: WorkspaceHost) -> bool:
    task_id = board_of(host).tasks[0].id
    return host.activity.waiting_for_checks == (CheckPlace(task_id, 1),)


def waiting_first(host: WorkspaceHost) -> Activity:
    task_id = board_of(host).tasks[0].id
    return Activity(kind="waiting_for_checks", task_id=task_id, position=1, busy=1)


async def verifying_in_a(plane: ControlPlane, a: WorkspaceHost) -> SessionConnection:
    in_a = await joined(plane, host=a)
    await runs(in_a)
    await eventually(lambda: checks_running(plane) == 1)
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
    assert checks_running(plane) == 0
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
    assert checks_running(plane) == 0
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
    assert checks_running(plane) == 0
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
    assert checks_running(plane) == 0
    await plane.close()


SLOW = CheckSet("slow", (VerificationStep("Soak", ("soak",), "slow"),))

RUN_SLOW = Trigger(on="manual", checks="slow", manual=True, label="Slow checks")


async def test_a_sets_run_waits_behind_another_workspaces_verification_then_runs() -> None:
    a_steps, gate = gated(True)
    b_steps = Steps(True)
    a = checked_workspace("a", a_steps, claims_done)
    triggers = {**TRIGGERS, OVERVIEW: RUN_SLOW}
    b = checked_workspace("b", b_steps, tree=FakeTree(), sets=(SLOW,), triggers=triggers)
    plane = capped(1, a, b)
    in_a = await verifying_in_a(plane, a)
    in_b = await joined(plane, host=b)
    await say(in_b, "fire", FireTrigger(trigger=OVERVIEW))
    await eventually(lambda: b.check_slots.waiting == 1)

    assert b_steps.runs == []
    gate.set()
    await eventually(lambda: b_steps.runs == ["Soak"])
    await asyncio.wait_for(idle(in_a), 5)
    await eventually(lambda: checks_running(plane) == 0)
    await plane.close()


async def test_switching_sessions_drops_the_place_in_line_of_the_session_left() -> None:
    a_steps, gate = gated(True)
    a = checked_workspace("a", a_steps, claims_done)
    b = checked_workspace("b", Steps())
    plane = capped(1, a, b)
    in_a = await verifying_in_a(plane, a)
    in_b = await joined(plane, host=b)
    left = asyncio.create_task(b.check_slots.acquire("b", b.saved_session.id, "t1"))
    await eventually(lambda: b.check_slots.waiting == 1)
    await say(in_b, "new", NewSession())

    assert await asyncio.wait_for(left, 5) is False
    assert b.check_slots.waiting == 0
    assert b.activity.waiting_for_checks == ()
    gate.set()
    await asyncio.wait_for(idle(in_a), 5)
    assert checks_running(plane) == 0
    await plane.close()
