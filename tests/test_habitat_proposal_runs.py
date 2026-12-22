"""A habitat builder's run: propose_habitat ends its turn with the proposal held on the run, and
a refused proposal leaves its turn going on; a proposal orbit fails to take ends the run, one
left queued as the run stops is answered, and one whose call is cancelled is still taken."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.outcomes import Outcome
from orbit.agent.application.ports import ProposalTaken, Reply, StoreFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.habitat_proposals import (
    HabitatProposal,
    ProposalLanded,
    ProposalVerdict,
)
from orbit.protocol import (
    CODER,
    HABITAT_BUILDER,
    ErrorOccurred,
    Event,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import ROLES, RUN_PLACE, Call, Script, build_desk

PROPOSAL: dict[str, Any] = {
    "dockerfile_path": "Containerfile",
    "target": None,
    "verify": [],
    "allowed_hosts": [],
    "notes": "A wolfi base with uv.",
}


async def run_task(role: str, *scripts: Script) -> tuple[AgentRun, Outcome]:
    """A run of one task in ``role``, played by ``scripts``, and how it ended."""
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="Write the habitat.", role=role))

    async def publish(event: Event) -> None:
        pass

    desk, _ = build_desk(publish, *scripts)

    run = AgentRun(task_id, Tasks(tasks, publish), None, desk)
    return run, await asyncio.wait_for(run.run(None, ".", place=RUN_PLACE), 5)


async def test_a_proposal_ends_the_builders_turn_held_on_the_run() -> None:
    async def proposes(call: Call) -> TurnEndReason:
        await call("get_task")
        reply = await call("propose_habitat", **PROPOSAL)
        assert not reply.is_error and "End your turn now." in reply.text
        again = await call("propose_habitat", **PROPOSAL)
        assert again.is_error and "finished" in again.text
        return "completed"

    run, outcome = await run_task(HABITAT_BUILDER, proposes)
    assert run.proposal == HabitatProposal("Containerfile", None, (), (), "A wolfi base with uv.")
    assert (outcome.status, outcome.reason, outcome.failure) == ("unverified", "", None)


async def test_a_refused_proposal_is_a_tool_error_naming_it_and_the_turn_goes_on() -> None:
    replies: list[tuple[bool, str]] = []

    async def proposes_badly_then_well(call: Call) -> TurnEndReason:
        await call("get_task")
        reply = await call("propose_habitat", **PROPOSAL | {"dockerfile_path": "../x"})
        replies.append((reply.is_error, reply.text))
        await call("propose_habitat", **PROPOSAL)
        return "completed"

    run, outcome = await run_task(HABITAT_BUILDER, proposes_badly_then_well)
    assert replies == [
        (
            True,
            "Proposal refused: dockerfile_path: Value error, '../x' isn't a relative path inside"
            " the project",
        )
    ]
    assert run.proposal is not None and run.proposal.dockerfile_path == "Containerfile"
    assert outcome.status == "unverified"


async def test_a_proposal_before_fetching_the_task_is_refused() -> None:
    async def proposes_first(call: Call) -> TurnEndReason:
        reply = await call("propose_habitat", **PROPOSAL)
        assert reply.is_error and "get_task" in reply.text
        await call("get_task")
        await call("give_up", reason="no Dockerfile can be built")
        return "completed"

    run, outcome = await run_task(HABITAT_BUILDER, proposes_first)
    assert run.proposal is None
    assert outcome.status == "gave_up"


async def test_a_coder_isnt_granted_propose_habitat() -> None:
    reply_texts: list[str] = []

    async def proposes(call: Call) -> TurnEndReason:
        await call("get_task")
        reply = await call("propose_habitat", **PROPOSAL)
        reply_texts.append(reply.text)
        await call("give_up", reason="wrong role")
        return "completed"

    run, _ = await run_task(CODER, proposes)
    assert run.proposal is None
    assert "propose_habitat" in reply_texts[0]


async def test_a_proposal_orbit_fails_to_take_ends_the_run_raising_why() -> None:
    async def take(taken: ProposalTaken) -> ProposalVerdict:
        raise StoreFailed("disk full")

    async def proposes(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("propose_habitat", **PROPOSAL)
        return "completed"

    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="Write the habitat.", role=HABITAT_BUILDER))

    async def publish(event: Event) -> None:
        pass

    desk, _ = build_desk(publish, proposes)

    desk.take_proposal = take
    run = AgentRun(task_id, Tasks(tasks, publish), None, desk)

    with pytest.raises(StoreFailed, match="disk full"):
        await asyncio.wait_for(run.run(None, ".", place=RUN_PLACE), 5)


CANCELLED = Reply("The task was cancelled.", is_error=True)


class GatedTake:
    """Takes proposals, each once ``gate`` is set, as landed; ``taken`` lists those it was
    given, and ``entered`` is set once one is waiting."""

    def __init__(self) -> None:
        self.gate = asyncio.Event()
        self.entered = asyncio.Event()
        self.taken: list[ProposalTaken] = []

    async def __call__(self, taken: ProposalTaken) -> ProposalVerdict:
        self.taken.append(taken)
        self.entered.set()
        await self.gate.wait()
        return ProposalLanded("abc123")


async def started(
    take: GatedTake,
    publish: Callable[[Event], Awaitable[None]],
    timeout_minutes: float | None = None,
) -> tuple[AgentRun, asyncio.Task[Outcome]]:
    """A builder's run, taking proposals with ``take`` and timing out after
    ``timeout_minutes``, whose agent has fetched its task and is working on it; the run
    publishes to ``publish``. The agent works until it's stopped, so it's given only a moment
    to exit."""
    fetched = asyncio.Event()

    async def works(call: Call) -> TurnEndReason:
        await call("get_task")
        fetched.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    builder = ROLES[HABITAT_BUILDER].model_copy(update={"timeout_minutes": timeout_minutes})
    roles = {**ROLES, HABITAT_BUILDER: builder}
    desk, _ = build_desk(publish, works, roles=roles, exit_grace=0.01)
    desk.take_proposal = take
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="Write the habitat.", role=HABITAT_BUILDER))
    run = AgentRun(task_id, Tasks(tasks, publish), None, desk)
    running = asyncio.create_task(run.run(None, ".", place=RUN_PLACE))
    await asyncio.wait_for(fetched.wait(), 5)
    return run, running


async def publish_nothing(event: Event) -> None:
    """Publish ``event`` to no one."""


async def test_a_proposal_left_queued_when_the_run_is_killed_is_answered_cancelled() -> None:
    take = GatedTake()
    run, running = await started(take, publish_nothing)
    call = asyncio.ensure_future(run.handle("propose_habitat", PROPOSAL))
    running.cancel()  # Before the run loop wakes to take the queued proposal.

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(running, 5)
    assert await asyncio.wait_for(call, 5) == CANCELLED
    assert (take.taken, run.proposal) == ([], None)


async def test_a_proposal_left_queued_when_the_run_times_out_is_answered_cancelled() -> None:
    take = GatedTake()
    runs: list[AgentRun] = []
    calls: list[asyncio.Future[Reply]] = []

    async def proposes_at_the_timeout(event: Event) -> None:
        if isinstance(event, ErrorOccurred) and "ran out of time" in event.message:
            calls.append(asyncio.ensure_future(runs[0].handle("propose_habitat", PROPOSAL)))
            await asyncio.sleep(0)  # The proposal is queued, with the run loop stopped.

    run, running = await started(take, proposes_at_the_timeout, timeout_minutes=0.005)
    runs.append(run)
    outcome = await asyncio.wait_for(running, 5)

    assert (outcome.status, outcome.detail) == ("error", "agent-1 ran out of time (0.005 minutes).")
    assert await asyncio.wait_for(calls[0], 5) == CANCELLED
    assert (take.taken, run.proposal) == ([], None)


async def test_a_proposal_whose_call_is_cancelled_is_still_taken_and_lands() -> None:
    take = GatedTake()
    calls: list[asyncio.Future[Reply]] = []

    async def proposes_then_disconnects(call: Call) -> TurnEndReason:
        await call("get_task")
        calls.append(asyncio.ensure_future(call("propose_habitat", **PROPOSAL)))
        await asyncio.wait_for(take.entered.wait(), 5)
        calls[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await calls[0]
        take.gate.set()
        return "completed"

    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="Write the habitat.", role=HABITAT_BUILDER))
    desk, _ = build_desk(publish_nothing, proposes_then_disconnects)
    desk.take_proposal = take
    run = AgentRun(task_id, Tasks(tasks, publish_nothing), None, desk)
    outcome = await asyncio.wait_for(run.run(None, ".", place=RUN_PLACE), 5)

    assert [taken.proposal for taken in take.taken] == [run.proposal]
    assert outcome.status == "completed"


async def test_a_second_proposal_while_the_first_is_held_is_refused_and_not_taken() -> None:
    take = GatedTake()
    run, running = await started(take, publish_nothing)
    first = asyncio.ensure_future(run.handle("propose_habitat", PROPOSAL))
    await asyncio.wait_for(take.entered.wait(), 5)

    second = await asyncio.wait_for(run.handle("propose_habitat", PROPOSAL), 5)
    take.gate.set()
    reply = await asyncio.wait_for(first, 5)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(running, 5)

    assert second == Reply("This task is finished. End your turn now.", is_error=True)
    assert not reply.is_error and "landed" in reply.text
    assert len(take.taken) == 1
