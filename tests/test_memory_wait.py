"""The memory gate across the workspaces a control plane serves: a coder's task, holding its slot,
and a check run, holding its own, wait while too little memory is free, their session saying how
much is free and needed, and start once enough is; ``ctrl+s``, removing the task or switching the
session ends the wait, giving the slot back, and without a gate nothing waits. The startup check
and a named set's run wait at the gate too, holding their slots, until enough is free or their
workspace is removed. With habitats enabled, the free-memory gate is left unset, and a
container's wait for its memory limit is told in its session's activity as the gate's waits
are."""

import asyncio
import itertools
from datetime import timedelta
from typing import Any

from orbit.agent import ControlPlane, PlaneParts, Verification, WorkspaceHost
from orbit.agent.application.check_slots import BACKGROUND, CheckSeat
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.ports import (
    HostPlace,
)
from orbit.agent.domain.memory import MEMORY_RECHECK, Memory, MemoryWait, convert_megabytes
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet, StepOutcome, StepPassed, VerificationStep
from orbit.protocol import (
    OVERVIEW,
    Activity,
    AddTask,
    CancelTurn,
    FireTrigger,
    NewSession,
    RemoveTask,
    RemoveWorkspace,
    RunTasks,
    SessionStateChanged,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import (
    STEP,
    TRIGGERS,
    Call,
    FakeTree,
    Script,
    Steps,
    board_of,
    build_host,
)
from tests.connection_helpers import joined, say, taken
from tests.habitat_path import HOST_PATH
from tests.memory_fakes import GB, FakeMemory, MovedClock, wait_in_bytes
from tests.plane_fakes import FakeSource, idle, payloads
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
    ids = iter(range(1, 10))
    parts = {
        "workspace": "/src/a",
        "workspace_id": "a",
        "new_id": lambda: f"a-{next(ids)}",
        "verification": Verification(steps),
    }
    host, _ = build_host(
        *scripts, root="/src/a", tokens="a-token", task_checks=(STEP,), parts=parts
    )
    return host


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
    assert host.activity.waiting_for_memory == (wait_in_bytes(task_id, LOW, 2 * GB),)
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
    assert host.activity.waiting_for_memory == (wait_in_bytes(task_id, LOW, 2 * GB),)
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

    async def check() -> StepOutcome:
        async with seat.hold("review-1"):
            return await steps(STEP, "/src/a", HostPlace())

    reviewing = asyncio.create_task(check())
    await eventually(lambda: len(host.activity.waiting_for_memory) == 2)

    await say(connection, "cancel", CancelTurn())

    await asyncio.wait_for(idle(connection), 5)
    assert plane.coders_running == 0
    assert host.activity.waiting_for_memory == (wait_in_bytes("review-1", LOW, 2 * GB),)
    memory.free = 3 * GB
    clock.move(timedelta(seconds=5))
    assert isinstance(await asyncio.wait_for(reviewing, 5), StepPassed)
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


SLOW = CheckSet("slow", (VerificationStep("Soak", ("soak",), "slow"),))
"""A named set of one step, Soak."""

RUN_SLOW = Trigger(on="manual", checks="slow", manual=True, label="Slow checks")
"""A trigger running :data:`SLOW` as it's fired by hand, configured under a built-in trigger's
name, ``overview``, as only those fire by hand."""


def background_workspace(
    steps: Steps, *, check_at_startup: bool = False, **options: Any
) -> WorkspaceHost:
    """The host of the workspace ``a``, with no agents' runs scripted, working in a tree, whose
    task checks are ``STEP``, played by ``steps``, as are its named sets' steps, checking at
    startup if ``check_at_startup``; ``options`` go to :func:`agents_for`, such as ``sets``."""
    ids = itertools.count(1)
    parts = {
        "workspace": "/src/a",
        "workspace_id": "a",
        "new_id": lambda: f"a-{next(ids)}",
        "verification": Verification(steps),
        "check_at_startup": check_at_startup,
        # The startup check, which the habitat's proof replaces, runs on the host path.
        **({"habitats": HOST_PATH} if check_at_startup else {}),
    }
    host, _ = build_host(
        root="/src/a",
        tokens="a-token",
        task_checks=(STEP,),
        tree=FakeTree(),
        parts=parts,
        **options,
    )
    return host


def background_waits(host: WorkspaceHost) -> tuple[MemoryWait, ...]:
    """The waits for memory of ``host``'s check runs no session owns."""
    return host.memory_gate.find_waits(host.workspace_id, BACKGROUND)


async def test_a_startup_check_waits_for_memory_holding_its_slot_then_runs() -> None:
    memory, clock = FakeMemory(LOW), MovedClock()
    steps = Steps(True)
    host = background_workspace(steps, check_at_startup=True)
    plane = gated(host, memory, clock)
    await joined(plane, host=host)
    await eventually(lambda: clock.sleeping == 1)

    assert clock.slept == [MEMORY_RECHECK]
    assert steps.runs == []
    assert plane.checks_running == 1
    assert background_waits(host) == (wait_in_bytes(None, LOW, 2 * GB),)
    memory.free = 3 * GB
    clock.move(MEMORY_RECHECK)
    await eventually(lambda: steps.runs == [STEP.name])
    await eventually(lambda: plane.checks_running == 0)
    assert background_waits(host) == ()
    await plane.close()


async def test_a_sets_run_waits_for_memory_holding_its_slot_then_runs() -> None:
    memory, clock = FakeMemory(LOW), MovedClock()
    steps = Steps(True)
    triggers = {**TRIGGERS, OVERVIEW: RUN_SLOW}
    host = background_workspace(steps, sets=(SLOW,), triggers=triggers)
    plane = gated(host, memory, clock)
    connection = await joined(plane, host=host)
    await say(connection, "fire", FireTrigger(trigger=OVERVIEW))
    await eventually(lambda: clock.sleeping == 1)

    assert clock.slept == [MEMORY_RECHECK]
    assert steps.runs == []
    assert plane.checks_running == 1
    assert background_waits(host) == (wait_in_bytes(None, LOW, 2 * GB),)
    memory.free = 3 * GB
    clock.move(MEMORY_RECHECK)
    await eventually(lambda: steps.runs == ["Soak"])
    await eventually(lambda: plane.checks_running == 0)
    assert background_waits(host) == ()
    await plane.close()


async def test_removing_a_workspace_ends_its_background_runs_wait_for_memory() -> None:
    memory, clock = FakeMemory(LOW), MovedClock()
    steps = Steps(True)
    host = background_workspace(steps, check_at_startup=True)
    plane = ControlPlane(
        [host],
        workspaces=FakeSource(),
        parts=PlaneParts(free_memory=memory.read, sleep=clock.sleep),
    )
    plane.gate_memory(2)
    connection = await joined(plane, host=host)
    await eventually(lambda: clock.sleeping == 1)

    await say(connection, "remove", RemoveWorkspace(workspace="a"))

    await eventually(lambda: clock.sleeping == 0)
    assert host.closing
    assert background_waits(host) == ()
    assert plane.checks_running == 0
    memory.free = 3 * GB
    clock.move(MEMORY_RECHECK)
    assert steps.runs == []
    await plane.close()


LIMIT = convert_megabytes(4096)
"""Each container's memory limit, and the memory a runner can give containers."""


async def capacity_of_4096() -> Memory:
    """A runner that can give containers 4096 MB."""
    return LIMIT


async def test_with_habitats_the_free_memory_gate_is_left_unset() -> None:
    memory, clock = FakeMemory(LOW), MovedClock()
    host = workspace(Steps())
    parts = PlaneParts(
        free_memory=memory.read, sleep=clock.sleep, container_capacity=capacity_of_4096
    )
    plane = ControlPlane([host], parts=parts)
    plane.gate_memory(2)

    assert await host.memory_gate.wait("a", host.saved_session.id, "t1")
    assert clock.slept == []
    await plane.close()


async def test_a_containers_wait_for_its_limit_is_told_in_its_sessions_activity() -> None:
    host = workspace(Steps())
    plane = ControlPlane([host], parts=PlaneParts(container_capacity=capacity_of_4096))
    connection = await joined(plane, host=host)
    taken(connection)
    other = host.container_memory.hold("b", "b-1", "t9", LIMIT)
    await other.__aenter__()
    waiting = host.container_memory.hold("a", host.saved_session.id, "t1", LIMIT)
    entering = asyncio.create_task(waiting.__aenter__())
    await eventually(lambda: host.activity.waiting_for_memory != ())

    needed = 4096 * 1024 * 1024
    assert host.activity.waiting_for_memory == (wait_in_bytes("t1", 0, needed),)
    wait = Activity(kind="waiting_for_memory", task_id="t1", free_bytes=0, needed_bytes=needed)
    assert wait in told_activity(connection)
    await other.__aexit__(None, None, None)
    await asyncio.wait_for(entering, 5)
    assert not host.activity.waiting_for_memory
    await waiting.__aexit__(None, None, None)
    await plane.close()
