"""The memory gate across the workspaces a control plane serves: a coder's task, holding its slot,
and a check run, holding its own, wait while too little memory is free, their session saying how
much is free and needed, and start once enough is; ``ctrl+s``, removing the task or switching the
session ends the wait, giving the slot back, and without a gate nothing waits."""

import asyncio
from datetime import timedelta

from orbit.agent import ControlPlane, HostParts, PlaneParts, Verification, WorkspaceHost
from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.connection import SessionConnection
from orbit.agent.domain.memory import MemoryWait
from orbit.protocol import (
    Activity,
    AddTask,
    CancelTurn,
    NewSession,
    RemoveTask,
    RunTasks,
    SessionStateChanged,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import STEP, Call, Script, Steps, agents_for, board_of
from tests.connection_helpers import joined, say, taken
from tests.memory_fakes import GB, FakeMemory, MovedClock
from tests.plane_fakes import idle, payloads
from tests.waiting import eventually

LOW = 1_200_000_000
"""The free memory, in bytes, below the gate of 2 GB."""


class Started:
    """Agents' runs that note each start in ``count``, then wait for ``gate`` before claiming
    their task done."""

    def __init__(self) -> None:
        self.count = 0
        self.gate = asyncio.Event()

    async def play(self, call: Call) -> TurnEndReason:
        self.count += 1
        await self.gate.wait()
        await call("get_task")
        await call("complete_task", summary="done")
        return "completed"


def workspace(steps: Steps, *scripts: Script) -> WorkspaceHost:
    """The host of the workspace ``a``, whose tasks run through agents playing ``scripts`` and
    are verified by ``STEP``, played by ``steps``, its sessions ``a-1``, ``a-2`` and so on."""
    agents, _ = agents_for(*scripts, root="/src/a", tokens="a-token", task_checks=(STEP,))
    ids = iter(range(1, 10))
    return WorkspaceHost(
        HostParts(
            agents=agents,
            workspace="/src/a",
            workspace_id="a",
            new_id=lambda: f"a-{next(ids)}",
            verification=Verification(steps),
        )
    )


def gated(
    host: WorkspaceHost, memory: FakeMemory, clock: MovedClock, gigabytes: float | None = 2
) -> ControlPlane:
    """A control plane serving ``host``, reading ``memory`` and sleeping on ``clock``, starting
    no coder or check run while less than ``gigabytes`` GB is free."""
    plane = ControlPlane([host], parts=PlaneParts(free_memory=memory.read, sleep=clock.sleep))
    plane.gate_memory(gigabytes)
    return plane


async def runs(connection: SessionConnection) -> None:
    """Have ``connection``'s workspace queue a coder's task and run it."""
    await say(connection, "add", AddTask(task=TaskSpec(prompt="Add a flag.")))
    await say(connection, "run", RunTasks())


def first_task(host: WorkspaceHost) -> str:
    """The id of ``host``'s first task."""
    return board_of(host).tasks[0].id


def told_activity(connection: SessionConnection) -> tuple[Activity, ...]:
    """What the last state sent to ``connection`` since last taken says is in progress."""
    events = payloads(taken(connection))
    return [event for event in events if isinstance(event, SessionStateChanged)][-1].activity


async def test_a_coders_task_waits_for_memory_then_starts_once_enough_is_free() -> None:
    started, memory, clock = Started(), FakeMemory(LOW), MovedClock()
    host = workspace(Steps(True), started.play)
    plane = gated(host, memory, clock)
    connection = await joined(plane, host=host)
    taken(connection)
    await runs(connection)
    await eventually(lambda: clock.sleeping == 1)

    task_id = first_task(host)
    assert host.activity.waiting_for_memory == (MemoryWait(task_id, LOW, 2 * GB),)
    wait = Activity(kind="waiting_for_memory", task_id=task_id, free_bytes=LOW, needed_bytes=2 * GB)
    assert wait in told_activity(connection)
    assert plane.coders_running == 1
    assert started.count == 0
    memory.free = 3 * GB
    clock.move(timedelta(seconds=5))
    await eventually(lambda: started.count == 1)
    assert not host.activity.waiting_for_memory
    started.gate.set()
    await asyncio.wait_for(idle(connection), 5)
    assert [state.status for state in board_of(host).tasks] == ["completed"]
    await plane.close()


async def test_a_check_run_waits_for_memory_holding_its_slot_then_runs() -> None:
    started, memory, clock = Started(), FakeMemory(3 * GB), MovedClock()
    steps = Steps(True)
    host = workspace(steps, started.play)
    plane = gated(host, memory, clock)
    connection = await joined(plane, host=host)
    await runs(connection)
    await eventually(lambda: started.count == 1)
    memory.free = LOW
    started.gate.set()
    await eventually(lambda: clock.sleeping == 1)

    task_id = first_task(host)
    assert host.activity.waiting_for_memory == (MemoryWait(task_id, LOW, 2 * GB),)
    assert plane.checks_running == 1
    assert steps.runs == []
    memory.free = 3 * GB
    clock.move(timedelta(seconds=5))
    await asyncio.wait_for(idle(connection), 5)
    assert steps.runs == [STEP.name]
    assert plane.checks_running == 0
    assert [state.status for state in board_of(host).tasks] == ["completed"]
    await plane.close()


async def test_removing_a_task_waiting_for_memory_frees_its_slot_and_starts_nothing() -> None:
    started, memory, clock = Started(), FakeMemory(LOW), MovedClock()
    host = workspace(Steps(), started.play)
    plane = gated(host, memory, clock)
    connection = await joined(plane, host=host)
    await runs(connection)
    await eventually(lambda: clock.sleeping == 1)

    await say(connection, "remove", RemoveTask(task_id=first_task(host)))

    await asyncio.wait_for(idle(connection), 5)
    assert plane.coders_running == 0
    assert not host.activity.waiting_for_memory
    assert started.count == 0
    await plane.close()


async def test_stopping_a_run_waiting_for_memory_frees_its_slot_and_starts_nothing() -> None:
    started, memory, clock = Started(), FakeMemory(LOW), MovedClock()
    host = workspace(Steps(), started.play)
    plane = gated(host, memory, clock)
    connection = await joined(plane, host=host)
    await runs(connection)
    await eventually(lambda: clock.sleeping == 1)

    await say(connection, "cancel", CancelTurn())

    await asyncio.wait_for(idle(connection), 5)
    assert plane.coders_running == 0
    assert not host.activity.waiting_for_memory
    assert [state.status for state in board_of(host).tasks] == ["pending"]
    assert started.count == 0
    await plane.close()


async def test_stopping_the_work_lane_keeps_another_lanes_check_waiting_for_memory() -> None:
    started, memory, clock = Started(), FakeMemory(LOW), MovedClock()
    steps = Steps(True)
    host = workspace(steps, started.play)
    plane = gated(host, memory, clock)
    connection = await joined(plane, host=host)
    await runs(connection)
    await eventually(lambda: clock.sleeping == 1)
    # Another run of the session asks for a check through its seat, for a task of its own.
    seat = CheckSeat(
        lambda: host.check_slots, "a", lambda: host.saved_session.id, lambda: host.memory_gate
    )

    async def check() -> tuple[bool, str]:
        async with seat.hold("review-1"):
            return await steps(STEP, "/src/a")

    reviewing = asyncio.create_task(check())
    await eventually(lambda: clock.sleeping == 2)

    await say(connection, "cancel", CancelTurn())

    await asyncio.wait_for(idle(connection), 5)
    assert plane.coders_running == 0
    assert host.activity.waiting_for_memory == (MemoryWait("review-1", LOW, 2 * GB),)
    memory.free = 3 * GB
    clock.move(timedelta(seconds=5))
    assert (await asyncio.wait_for(reviewing, 5))[0] is True
    assert steps.runs == [STEP.name]
    assert started.count == 0
    await plane.close()


async def test_switching_sessions_ends_the_waits_for_memory_of_the_session_left() -> None:
    memory, clock = FakeMemory(LOW), MovedClock()
    host = workspace(Steps())
    plane = gated(host, memory, clock)
    connection = await joined(plane, host=host)
    # A switch is refused while a task runs, so the session's wait is begun straight away.
    left = asyncio.create_task(host.memory_gate.wait("a", host.saved_session.id, "t1"))
    await eventually(lambda: clock.sleeping == 1)

    await say(connection, "new", NewSession())

    assert await asyncio.wait_for(left, 5) is False
    assert not host.activity.waiting_for_memory
    await plane.close()


async def test_without_a_gate_a_task_starts_whatever_memory_is_free() -> None:
    started, memory, clock = Started(), FakeMemory(LOW), MovedClock()
    host = workspace(Steps(True), started.play)
    plane = gated(host, memory, clock, gigabytes=None)
    connection = await joined(plane, host=host)
    await runs(connection)

    await eventually(lambda: started.count == 1)
    started.gate.set()
    await asyncio.wait_for(idle(connection), 5)
    assert clock.slept == []
    await plane.close()
