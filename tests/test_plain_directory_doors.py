"""A plain directory's host at the three doors no command's refusal guards: autopilot's carry-on,
a consultation's delivery and a pair's text to the planner each start a planner's turn, which
ends in error saying to run ``git init``, as no place can be made for it, and launches
nothing."""

from typing import Any

from orbit.agent.application.task_pairs import PairSide
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.sessions import SavedConsultation
from orbit.protocol import (
    AGENT_FAILED,
    PLANNER,
    ActivateSession,
    ConsultationAnswered,
    ErrorOccurred,
    Event,
    TurnFinished,
)
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal
from tests.agent_fakes import (
    NO_TREE,
    ROLES,
    ScriptedLauncher,
    chats,
    desk_of,
    events_until,
    of_type,
    send,
    session_for,
    sole,
)
from tests.session_builders import saved, store_with

EXPERIMENTER = "experimenter"
CONSULTING = {
    **ROLES,
    PLANNER: ROLES[PLANNER].model_copy(update={"consults": (EXPERIMENTER,)}),
    EXPERIMENTER: ROLES[PLANNER].model_copy(update={"lane": EXPERIMENTER}),
}
"""The built-in roles, with a planner consulting an experimenter in its own lane."""

PENDING = SavedConsultation(number=1, asker=PLANNER, consultant=EXPERIMENTER, title="Check X")


def host_directory(**options: Any) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """A plain directory's host, as orbit builds one, with neither tree nor habitat checkouts,
    so nothing houses its agents, and the launcher that would play them."""
    session, _, launcher = session_for(tree=NO_TREE, **options)
    launcher.planner_turns = [chats]
    desk = desk_of(session)
    assert desk is not None
    agents = desk.agents
    assert (agents.tree, agents.mounts, agents.containers) == (None, None, None)
    return session, launcher


def is_refused_unstarted(events: list[Event], launcher: ScriptedLauncher) -> bool:
    """Whether ``events`` hold one planner's turn that ended in error saying to run
    ``git init``, with nothing launched by ``launcher``."""
    said = [(e.code, e.message) for e in events if isinstance(e, ErrorOccurred)]
    refused = said == [(AGENT_FAILED, word_work_refusal(NOT_A_REPOSITORY))]
    return refused and sole(events, TurnFinished).reason == "error" and launcher.launches == []


async def test_in_a_plain_directory_autopilots_carry_on_ends_in_error_saying_to_run_git_init() -> (
    None
):
    session, launcher = host_directory()

    session._seats.planner.carry_on("Carry on.")
    events = await events_until(session, of_type(TurnFinished))
    await session.close()

    assert is_refused_unstarted(events, launcher)


async def test_in_a_plain_directory_a_consultations_delivery_ends_in_error_the_same_way() -> None:
    store = store_with(saved("talks", consultations=(PENDING,)))
    session, launcher = host_directory(roles=CONSULTING, store=store)

    await send(session, ActivateSession(session="talks"))
    events = await events_until(session, of_type(TurnFinished))
    await session.close()

    assert sole(events, ConsultationAnswered).interrupted == "orbit restarted"
    assert is_refused_unstarted(events, launcher)


async def test_in_a_plain_directory_a_pairs_text_to_the_planner_ends_in_error_the_same_way() -> (
    None
):
    session, launcher = host_directory()
    side = session.make_pair_side()
    assert isinstance(side, PairSide)

    side.ask_planner("Your pair's contract changed.")
    events = await events_until(session, of_type(TurnFinished))
    await session.close()

    assert is_refused_unstarted(events, launcher)
