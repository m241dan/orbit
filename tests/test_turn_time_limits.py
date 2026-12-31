import asyncio
from collections.abc import Mapping
from datetime import timedelta

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.outcomes import Outcome
from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.ports import KilledForMemory, ResumeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.turn_deadlines import DeadlineClock
from orbit.agent.application.verifier import Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.roles import Role
from orbit.agent.domain.trees import NotTaken
from orbit.protocol import (
    PLANNER,
    TIMED_OUT,
    ErrorOccurred,
    Event,
    Settings,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROLES,
    RUN_PLACE,
    Call,
    Script,
    Steps,
    build_desk,
    gated_planner,
    local_step_images,
    verified,
)
from tests.background_fakes import FakeMonotonicClock, GatedSleep
from tests.memory_fakes import GatedMemory
from tests.waiting import eventually

TWO_MINUTES = timedelta(minutes=2)
OUT_OF_TIME = "agent-1 ran out of time (2 minutes)."


class Limited:
    """A desk whose roles have two minutes each, on a fake clock and sleep, its turns waiting for
    :attr:`memory`; what it publishes goes to :attr:`events`."""

    def __init__(self, *scripts: Script) -> None:
        self.clock, self.sleep, self.memory = FakeMonotonicClock(), GatedSleep(), GatedMemory()
        self.events: list[Event] = []
        roles = timed(ROLES, 2)
        self.checks = verified(Steps(True))
        self.desk, self.launcher = build_desk(
            self.publish,
            *scripts,
            roles=roles,
            task_checks=self.checks.task_checks,
            deadline_clock=DeadlineClock(self.clock, self.sleep),
        )
        self.desk.container_memory = lambda: self.memory

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    def run(self) -> asyncio.Task[Outcome]:
        tasks = TaskBoard()
        task_id = tasks.add(TaskSpec(prompt="Add a flag.", role="coder"))
        board = Tasks(tasks, self.publish)
        checks = self.desk.agents.checks
        verifier = Verifier(
            self.checks.verification, lambda: checks.task_checks, board, self.publish
        )
        verifier.images = local_step_images()
        agent_run = AgentRun(task_id, board, verifier, self.desk)
        return asyncio.create_task(agent_run.run(NotTaken(), ".", place=RUN_PLACE))

    async def pass_time(self, length: timedelta) -> None:
        """Move the clock on by ``length`` and wake the deadline's sleep, waiting until it sleeps
        again or has ended."""
        asked = len(self.sleep.lengths)
        await eventually(lambda: self.sleep.sleeping)
        self.clock.move_on(length)
        self.sleep.wake()
        await eventually(lambda: len(self.sleep.lengths) > asked or not self.sleep.sleeping)


def timed(roles: Mapping[str, Role], minutes: float) -> dict[str, Role]:
    return {
        name: role.model_copy(update={"timeout_minutes": minutes}) for name, role in roles.items()
    }


def gated_claim(gate: asyncio.Event, fetched: asyncio.Event) -> Script:
    async def claims_once_let(call: Call) -> TurnEndReason:
        await call("get_task")
        fetched.set()
        await gate.wait()
        reply = await call("complete_task", summary="added it")
        assert "passed" in reply.text
        return "completed"

    return claims_once_let


def errors_of(events: list[Event]) -> list[ErrorOccurred]:
    return [event for event in events if isinstance(event, ErrorOccurred)]


async def test_a_turn_waiting_past_its_limit_for_memory_then_runs_and_completes() -> None:
    gate, fetched = asyncio.Event(), asyncio.Event()
    limited = Limited(gated_claim(gate, fetched))
    running = limited.run()
    await eventually(lambda: limited.memory.waiting == 1)
    limited.clock.move_on(timedelta(minutes=5))
    limited.memory.opened.set()
    await asyncio.wait_for(fetched.wait(), 5)

    await limited.pass_time(timedelta(minutes=1))
    gate.set()

    outcome = await asyncio.wait_for(running, 5)
    assert outcome.status == "completed"
    assert errors_of(limited.events) == []
    assert limited.sleep.lengths[-1] == timedelta(minutes=1)


async def test_a_turn_running_past_its_limit_once_it_has_memory_times_out() -> None:
    gate, fetched = asyncio.Event(), asyncio.Event()
    limited = Limited(gated_claim(gate, fetched))
    running = limited.run()
    await eventually(lambda: limited.memory.waiting == 1)
    limited.clock.move_on(timedelta(minutes=5))
    limited.memory.opened.set()
    await asyncio.wait_for(fetched.wait(), 5)

    await limited.pass_time(TWO_MINUTES)

    outcome = await asyncio.wait_for(running, 5)
    assert (outcome.status, outcome.detail) == ("error", OUT_OF_TIME)
    assert errors_of(limited.events) == [
        ErrorOccurred(agent_id="agent-1", code=TIMED_OUT, message=OUT_OF_TIME)
    ]


async def test_a_resumed_turn_waiting_in_the_line_again_keeps_the_time_it_had_left() -> None:
    gate, fetched = asyncio.Event(), asyncio.Event()
    limited = Limited()

    async def killed_after_a_while(call: Call) -> TurnEndReason:
        await call("get_task")
        limited.clock.move_on(timedelta(seconds=30))
        limited.memory.opened.clear()
        raise KilledForMemory("claude was killed for memory")

    limited.launcher.scripts.extend([killed_after_a_while, gated_claim(gate, fetched)])
    limited.memory.opened.set()
    running = limited.run()
    await eventually(lambda: limited.memory.waiting == 1 and limited.memory.holding == 0)
    limited.clock.move_on(timedelta(hours=1))
    limited.memory.opened.set()
    await asyncio.wait_for(fetched.wait(), 5)

    await limited.pass_time(timedelta(seconds=30))
    assert limited.sleep.lengths[-1] == timedelta(minutes=1)
    gate.set()

    outcome = await asyncio.wait_for(running, 5)
    assert outcome.status == "completed"
    assert errors_of(limited.events) == []


async def test_cancelling_a_run_whose_turn_waits_in_the_line_ends_it_holding_nothing() -> None:
    gate, fetched = asyncio.Event(), asyncio.Event()
    limited = Limited(gated_claim(gate, fetched))
    running = limited.run()
    await eventually(lambda: limited.memory.waiting == 1)

    running.cancel()

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(running, 5)
    assert (limited.memory.waiting, limited.memory.holding) == (0, 0)
    assert not limited.sleep.sleeping


async def test_a_conversational_turn_waiting_past_its_limit_for_memory_then_completes() -> None:
    gate = asyncio.Event()
    limited = Limited()
    limited.launcher.planner_turns = [gated_planner(gate)]
    chat = PlannerChat(limited.desk, Tasks(TaskBoard(), limited.publish), lambda: (), PLANNER)
    answering = asyncio.create_task(chat.answer("Plan.", Settings()))
    await eventually(lambda: limited.memory.waiting == 1)
    limited.clock.move_on(timedelta(minutes=5))
    limited.memory.opened.set()
    await eventually(lambda: limited.memory.holding == 1)

    await limited.pass_time(timedelta(minutes=1))
    gate.set()

    assert await asyncio.wait_for(answering, 5) == "completed"
    assert errors_of(limited.events) == []
    assert limited.sleep.lengths[-1] == timedelta(minutes=1)


async def test_a_fresh_conversation_waiting_in_the_line_again_keeps_the_time_it_had_left() -> None:
    gate = asyncio.Event()
    limited = Limited()

    async def loses_resume_after_a_while(call: Call) -> TurnEndReason:
        limited.clock.move_on(timedelta(seconds=30))
        limited.memory.opened.clear()
        raise ResumeFailed("No conversation found with session ID: saved-1")

    limited.launcher.planner_turns = [loses_resume_after_a_while, gated_planner(gate)]
    chat = PlannerChat(limited.desk, Tasks(TaskBoard(), limited.publish), lambda: (), PLANNER)
    chat.restore("saved-1")
    limited.memory.opened.set()
    answering = asyncio.create_task(chat.answer("Carry on.", Settings()))
    await eventually(lambda: limited.memory.waiting == 1 and limited.memory.holding == 0)
    limited.clock.move_on(timedelta(hours=1))
    limited.memory.opened.set()
    await eventually(lambda: limited.memory.holding == 1)

    await limited.pass_time(timedelta(seconds=30))
    assert limited.sleep.lengths[-1] == timedelta(minutes=1)
    gate.set()

    assert await asyncio.wait_for(answering, 5) == "completed"
    assert errors_of(limited.events) == []
    assert limited.launcher.resumed == ["saved-1", None]
