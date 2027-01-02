from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.roles import Role
from orbit.agent.domain.sessions import SavedCopy
from orbit.protocol import PLANNER, ActivateSession, SendMessage, Snapshot
from tests.agent_fakes import (
    ROLES,
    START,
    FakeStore,
    ScriptedLauncher,
    build_host,
    chats,
    events_until,
    idle,
    last_of,
    send,
)
from tests.session_builders import opened, saved, store_with

EXPERIMENTER = "experimenter"
LAB = "lab"

EXPERIMENTER_ROLE = ROLES[PLANNER].model_copy(
    update={"instructions": "You experiment.", "lane": LAB, "workspace": "copy"}
)

EXPERIMENTING: dict[str, Role] = {**ROLES, EXPERIMENTER: EXPERIMENTER_ROLE}

EARLIER_COPY = "/repo/.git/orbit/copies/copy-earlier"


def recording_a_copy() -> FakeStore:
    copy = SavedCopy(path=EARLIER_COPY, last_turn=START)
    return store_with(saved("talks", copies={EXPERIMENTER: copy}))


def experimenting(store: FakeStore) -> tuple[WorkspaceHost, ScriptedLauncher]:
    host, launcher = build_host(roles=EXPERIMENTING, parts={"store": store})
    launcher.planner_turns = [chats]
    return host, launcher


async def test_a_session_recording_a_copy_opens() -> None:
    session, _ = experimenting(recording_a_copy())
    events = await opened(session, ActivateSession(session="talks"))
    assert last_of(Snapshot, events).session.id == "talks"
    await session.close()


async def test_a_role_whose_copy_a_session_records_takes_its_turn_in_a_checkout() -> None:
    store = recording_a_copy()
    session, launcher = experimenting(store)
    await opened(session, ActivateSession(session="talks"))
    await send(session, SendMessage(agent=EXPERIMENTER, text="Run it."))
    await events_until(session, idle(LAB))
    [launch] = launcher.launches
    assert launch.cwd.endswith("/copy-1") and launch.cwd != EARLIER_COPY
    assert store.last.id == "talks" and store.last.copies == {}
    await session.close()
