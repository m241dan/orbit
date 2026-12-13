"""A habitat builder's run: propose_habitat ends its turn with the proposal held on the run, and
a refused proposal leaves its turn going on; a proposal orbit fails to take ends the run."""

import asyncio
from typing import Any

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.outcomes import Outcome
from orbit.agent.application.ports import ProposalTaken, StoreFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.habitat_proposals import HabitatProposal, ProposalVerdict
from orbit.protocol import CODER, HABITAT_BUILDER, Event, TaskSpec, TurnEndReason
from tests.agent_fakes import Call, Script, agents_for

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
    agents, _ = agents_for(*scripts)

    async def publish(event: Event) -> None:
        pass

    run = AgentRun(task_id, Tasks(tasks, publish), None, AgentDesk(agents, publish))
    return run, await asyncio.wait_for(run.run(None, "."), 5)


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
    agents, _ = agents_for(proposes)

    async def publish(event: Event) -> None:
        pass

    desk = AgentDesk(agents, publish)
    desk.take_proposal = take
    run = AgentRun(task_id, Tasks(tasks, publish), None, desk)

    with pytest.raises(StoreFailed, match="disk full"):
        await asyncio.wait_for(run.run(None, "."), 5)
