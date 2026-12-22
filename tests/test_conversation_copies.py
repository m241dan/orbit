"""A conversational role working in a copy, whose session records a copy an earlier orbit left:
its turns run in a checkout of the mirror, leaving the copy recorded across a switch of session
and a restart; a reset removes it, as does its role's TTL passing, and starting up removes the
copies past their role's TTL and those left over."""

from datetime import datetime, timedelta

from orbit.agent.api import WorkspaceHost
from orbit.agent.application.role_copies import RoleCopies
from orbit.agent.domain.roles import Role
from orbit.agent.domain.sessions import SavedCopy
from orbit.protocol import (
    PLANNER,
    ActivateSession,
    ConversationReset,
    NewSession,
    ResetConversation,
    SendMessage,
)
from tests.agent_fakes import (
    ROLES,
    START,
    FakeCopies,
    FakeStore,
    ScriptedLauncher,
    Ticks,
    build_host,
    chats,
    events_until,
    greet,
    idle,
    send,
)
from tests.session_builders import opened, saved, store_with
from tests.waiting import eventually

EXPERIMENTER = "experimenter"
LAB = "lab"
"""A conversational role working in a copy, and the lane it answers in."""

EXPERIMENTER_ROLE = ROLES[PLANNER].model_copy(
    update={"instructions": "You experiment.", "lane": LAB, "workspace": "copy"}
)

EXPERIMENTING: dict[str, Role] = {**ROLES, EXPERIMENTER: EXPERIMENTER_ROLE}


def experimenting(store: FakeStore, copies: FakeCopies) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """A session whose experimenter's earlier copies are ``copies``, saved in ``store`` as
    ``session-1``, then ``session-2`` and so on."""
    ids = iter(f"session-{n}" for n in range(1, 100))
    parts = {"store": store, "clock": Ticks(), "new_id": lambda: next(ids)}
    host, launcher = build_host(roles=EXPERIMENTING, copies=copies, parts=parts)
    launcher.planner_turns = [chats] * 6
    return host, launcher


def recording(path: str, last_turn: datetime = START) -> tuple[FakeStore, FakeCopies]:
    """A store whose session ``talks`` records the experimenter's copy at ``path``, last used
    at ``last_turn``, as an earlier orbit left it, and the copies left, that one alone."""
    copy = SavedCopy(path=path, last_turn=last_turn)
    return store_with(saved("talks", copies={EXPERIMENTER: copy})), FakeCopies(path)


async def experiment(session: WorkspaceHost) -> None:
    """Message the experimenter and wait for its turn to end."""
    await send(session, SendMessage(agent=EXPERIMENTER, text="Run it."))
    await events_until(session, idle(LAB))


def directories(launcher: ScriptedLauncher) -> list[str]:
    """The directory each agent launched in, in turn."""
    return [launch.cwd for launch in launcher.launches]


async def test_a_roles_turn_runs_in_a_checkout_leaving_its_recorded_copy_as_it_is() -> None:
    store, copies = recording("/copies/earlier")
    session, launcher = experimenting(store, copies)
    await opened(session, ActivateSession(session="talks"))
    await experiment(session)
    [directory] = directories(launcher)
    assert directory.endswith("/copy-1") and directory != "/copies/earlier"
    assert store.last.copies[EXPERIMENTER] == SavedCopy(path="/copies/earlier", last_turn=START)
    await session.close()
    assert copies.removed == []  # Kept until its role's TTL passes.


async def test_a_reset_removes_the_recorded_copy() -> None:
    store, copies = recording("/copies/earlier")
    session, _ = experimenting(store, copies)
    await opened(session, ActivateSession(session="talks"))
    await experiment(session)
    await send(session, ResetConversation(agent=EXPERIMENTER))
    await events_until(session, lambda e: e == ConversationReset(agent=EXPERIMENTER))
    assert (copies.removed, store.last.copies) == (["/copies/earlier"], {})
    await session.close()


async def test_a_switch_away_and_back_keeps_the_recorded_copy() -> None:
    store, copies = recording("/copies/earlier")
    session, _ = experimenting(store, copies)
    await opened(session, ActivateSession(session="talks"))
    await opened(session, NewSession())
    assert role_copies(session).held == {}
    await opened(session, ActivateSession(session="talks"))
    assert list(role_copies(session).held) == [EXPERIMENTER]
    assert copies.removed == []
    await session.close()


async def test_startup_removes_expired_and_unrecorded_copies_keeping_the_others() -> None:
    old = SavedCopy(path="/copies/old", last_turn=START - timedelta(hours=25))
    young = SavedCopy(path="/copies/young", last_turn=START - timedelta(hours=1))
    store = store_with(
        saved("a", copies={EXPERIMENTER: old}), saved("b", copies={EXPERIMENTER: young})
    )
    copies = FakeCopies("/copies/old", "/copies/young", "/copies/stray")
    session, _ = experimenting(store, copies)
    await greet(session)
    await eventually(lambda: copies.removed == ["/copies/old", "/copies/stray"])
    await session.close()
    assert copies.left == ["/copies/young"]


def role_copies(session: WorkspaceHost) -> RoleCopies:
    """The copies ``session`` records for its conversational roles."""
    copies = session._copies
    assert copies is not None
    return copies


async def test_the_open_sessions_recorded_copy_expires_once_its_roles_ttl_has_passed() -> None:
    store, copies = recording("/copies/earlier")
    session, _ = experimenting(store, copies)
    await opened(session, ActivateSession(session="talks"))
    ttl = EXPERIMENTER_ROLE.copy_ttl_hours
    role_copies(session)._clock = lambda: START + timedelta(hours=ttl, minutes=1)
    await role_copies(session).expire({EXPERIMENTER: ttl})
    assert copies.removed == ["/copies/earlier"]
    assert store.last.copies == {}
    await session.close()
