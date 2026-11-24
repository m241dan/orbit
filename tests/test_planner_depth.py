"""The planner's depth: the text of the depth in effect follows the planner's instructions in
every turn's launch, whatever its instructions are, and no other role is told one."""

import asyncio
from collections.abc import Mapping
from typing import Any

import pytest

from orbit.agent import WorkspaceHost
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import AgentLaunch, Reply
from orbit.agent.domain.roles import Role
from orbit.agent.external.built_in_roles import read_planner_depths
from orbit.protocol import (
    PLANNER,
    REVIEWER,
    ConversationReset,
    Event,
    PlannerDepth,
    ResetConversation,
    Settings,
)
from tests.agent_fakes import (
    ROLES,
    agents_for,
    chats,
    claims_done,
    events_until,
    of_type,
    plan,
    run,
    send,
    session_for,
)

DEPTHS: Mapping[PlannerDepth, str] = {
    "technical": "## Depth: technical\n\nAsk about the design too.",
    "behaviour": "## Depth: behaviour\n\nAsk as above.",
    "product": "## Depth: product\n\nAsk about the top level only.",
}
"""Stand-in texts for each of the planner's depths."""


class Unanswered:
    """A run that answers no call."""

    async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply:
        raise AssertionError(f"{tool} wasn't expected")


async def ignore(event: Event) -> None:
    """Publish ``event`` nowhere."""


def planner_at(depth: PlannerDepth | None, **fields: object) -> dict[str, Role]:
    """:data:`ROLES` with the planner at ``depth``, with ``fields`` changed too."""
    planner = ROLES[PLANNER].model_copy(update={"depth": depth, **fields})
    return {**ROLES, PLANNER: planner}


async def planner_launch(roles: Mapping[str, Role] = ROLES) -> AgentLaunch:
    """How the planner, in ``roles``, is launched for its first turn, told :data:`DEPTHS`."""
    session, _, launcher = session_for(roles=roles, planner_depths=DEPTHS)
    launcher.planner_turns = [chats]
    await plan(session, "Plan.")
    await session.close()
    [launch] = launcher.launches
    return launch


async def test_a_planner_with_no_depth_is_told_the_behaviour_depth_last() -> None:
    launch = await planner_launch()
    assert launch.instructions == f"You are orbit's planner.\n\n{DEPTHS['behaviour']}"


@pytest.mark.parametrize("depth", ["technical", "product"])
async def test_a_planner_given_a_depth_is_told_that_depth_last(depth: PlannerDepth) -> None:
    launch = await planner_launch(planner_at(depth))
    assert launch.instructions == f"You are orbit's planner.\n\n{DEPTHS[depth]}"


async def test_a_planner_with_its_projects_instructions_is_still_told_its_depth() -> None:
    launch = await planner_launch(planner_at("product", instructions="Plan our way."))
    assert launch.instructions == f"Plan our way.\n\n{DEPTHS['product']}"


async def test_the_shipped_depth_follows_the_planners_skills() -> None:
    session, _, launcher = session_for(planner_depths=read_planner_depths())
    launcher.planner_turns = [chats]
    await plan(session, "Plan.")
    await session.close()
    [launch] = launcher.launches
    assert launch.instructions.endswith(
        "\n\n## Depth: behaviour\n\nThe user has chosen behaviour depth: interrogate as above."
    )


async def reset(session: WorkspaceHost) -> list[Event]:
    """The events from asking to reset the planner of ``session`` until it's reset."""
    await send(session, ResetConversation(agent=PLANNER))
    return await events_until(session, of_type(ConversationReset))


async def test_a_reset_takes_the_depth_the_project_sets_now() -> None:
    reread = planner_at("technical")[PLANNER]
    session, _, launcher = session_for(planner_depths=DEPTHS, planner_role=lambda: reread)
    launcher.planner_turns = [chats, chats]
    await plan(session, "Plan.")
    await reset(session)
    await plan(session, "Plan again.")
    await session.close()
    first, fresh = launcher.launches
    assert first.instructions.endswith(DEPTHS["behaviour"])
    assert fresh.instructions.endswith(DEPTHS["technical"])


async def test_a_coder_is_told_no_depth() -> None:
    session, _, launcher = session_for(claims_done, planner_depths=DEPTHS)
    await asyncio.wait_for(run(session), 5)
    await session.close()
    [launch] = launcher.launches
    assert launch.instructions == "You are orbit's coder."


async def test_a_reviewer_is_told_no_depth() -> None:
    agents, _ = agents_for(planner_depths=DEPTHS)
    desk = AgentDesk(agents, ignore)
    reviewer = desk.open(Unanswered(), REVIEWER, "1")
    launch = await desk.launch(reviewer, "Review.", Settings(), ".")
    await desk.stop()
    assert launch.instructions == "You are orbit's reviewer."
