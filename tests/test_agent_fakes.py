import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.protocol import (
    PLANNER,
    AgentRequest,
    BusyChanged,
    Event,
    Notice,
    SendMessage,
    SettingsChanged,
    TurnEndReason,
)
from tests import agent_fakes
from tests.agent_fakes import (
    Call,
    FakeTree,
    agent_exited,
    chats,
    claims_done,
    events_until,
    idle,
    last_of,
    list_events_of,
    send,
    session_for,
    settle,
    sole,
    start,
    wait_until_settled,
)
from tests.memory_fakes import SHARED_GATE, as_pod, as_turn
from tests.waiting import eventually

MIXED: list[Event] = [
    Notice(message="first"),
    BusyChanged(busy=True),
    Notice(message="second"),
]


def test_listing_events_of_a_kind_keeps_only_that_kind_in_order() -> None:
    notices = list_events_of(Notice, MIXED)
    assert [notice.message for notice in notices] == ["first", "second"]


def test_listing_events_of_a_kind_absent_from_the_events_gives_none() -> None:
    assert list_events_of(SettingsChanged, iter(MIXED)) == []


def test_the_sole_event_of_a_kind_is_the_only_one_listed() -> None:
    assert sole(BusyChanged, MIXED) == BusyChanged(busy=True)


def test_the_sole_event_of_a_kind_fails_when_there_are_two() -> None:
    with pytest.raises(ValueError, match="too many values"):
        sole(Notice, MIXED)


def test_the_last_event_of_a_kind_is_the_latest_listed() -> None:
    assert last_of(Notice, MIXED).message == "second"


async def test_events_until_fails_naming_the_event_when_it_never_comes() -> None:
    session, _, _ = session_for()
    with pytest.raises(AssertionError, match=r"agent_exited\('nobody'\) within 0.05s"):
        await events_until(session, agent_exited("nobody"), timeout=0.05)


async def test_events_until_fails_saying_what_describe_makes_of_the_events_seen() -> None:
    session, _, _ = session_for()
    with pytest.raises(AssertionError, match=r"within 0.05s\nsaw \d+ events"):
        await events_until(
            session,
            agent_exited("nobody"),
            timeout=0.05,
            describe=lambda events: f"saw {len(events)} events",
        )


async def test_waiting_until_settled_gives_the_events_up_to_the_task_settling_as_asked() -> None:
    session, _, _ = session_for(claims_done)
    await start(session, "Fix parsing.")

    events = await wait_until_settled(session, "1", "completed")

    assert any(isinstance(e, BusyChanged) and e.busy for e in events)


async def crashes(call: Call) -> TurnEndReason:
    await call("get_task")
    raise RuntimeError("the script broke")


async def test_waiting_until_settled_fails_at_once_naming_how_the_task_settled_and_why() -> None:
    session, _, _ = session_for(crashes)
    await start(session, "Fix parsing.")

    with pytest.raises(AssertionError) as raised:
        await wait_until_settled(session, "1", "completed", timeout=60)
    await session.close()

    assert "task 1: error" in str(raised.value)
    assert "the script broke" in str(raised.value)


async def test_waiting_until_settled_times_out_saying_what_the_session_was_doing() -> None:
    gate = asyncio.Event()

    async def waits_in_a_call(call: Call) -> TurnEndReason:
        await call("get_task")
        await gate.wait()
        return "completed"

    session, _, _ = session_for(waits_in_a_call)
    await start(session, "Fix parsing.")

    with pytest.raises(AssertionError) as raised:
        await wait_until_settled(session, "1", "completed", timeout=0.2)
    gate.set()
    await session.close()

    message = str(raised.value)
    assert "no event matched task_settled('1') within 0.2s" in message
    assert "task 1: running" in message
    assert "run agent-1: working" in message
    assert "check slots: 0 taken" in message
    assert "AgentReply" in message


GIGABYTE = convert_megabytes(1024)


async def find_two_gigabytes() -> Memory:
    return GIGABYTE + GIGABYTE


@asynccontextmanager
async def held_lines(session: WorkspaceHost) -> AsyncIterator[None]:
    """Hold ``session``'s one check slot and half its memory for a turn, and have another asker
    wait in line for each."""
    memory = ContainerMemory(SHARED_GATE, find_two_gigabytes)
    session.container_memory = memory
    session.check_slots.cap(1)
    async with memory.hold("ws", "first", "1", GIGABYTE, as_turn("ahead")):
        await session.check_slots.acquire("ws", "first", "1")
        waits = [
            asyncio.ensure_future(hold_briefly(memory, GIGABYTE + GIGABYTE)),
            asyncio.ensure_future(session.check_slots.acquire("ws", "second", "2")),
        ]
        await eventually(lambda: session.check_slots.waiting == 1)
        await eventually(lambda: memory.find_waits("ws", "second") != ())
        try:
            yield
        finally:
            for wait in waits:
                wait.cancel()
            await asyncio.gather(*waits, return_exceptions=True)


async def hold_briefly(memory: ContainerMemory, limit: Memory) -> None:
    async with memory.hold("ws", "second", "2", limit, as_pod("behind")):
        pass


async def test_a_described_session_names_what_waits_for_memory_and_check_slots() -> None:
    session, _, _ = session_for()

    async with held_lines(session):
        message = agent_fakes.describe_session(session, "1", [])
    await session.close()

    assert "task 1: missing" in message
    assert "no runs" in message
    assert "memory line: ws/second for 2 at behind" in message
    assert "check slots: 1 taken" in message
    assert "check slot line: ws/second for 2" in message


async def test_a_described_session_names_the_calls_not_yet_answered() -> None:
    session, _, _ = session_for()
    asked = AgentRequest(agent_id="agent-1", request_id="r1", tool="complete_task", arguments={})

    message = agent_fakes.describe_session(session, "1", [asked])
    await session.close()

    assert "unanswered: complete_task from agent-1" in message


async def test_events_until_stops_at_the_first_done_event_leaving_out_skipped_ones() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [chats]
    await send(session, SendMessage(agent=PLANNER, text="hello"))
    events = await events_until(session, idle("planner"), skip=(SettingsChanged,))

    assert events[-1] == BusyChanged(busy=False, lane="planner")
    assert not any(isinstance(e, SettingsChanged) for e in events)


async def test_settle_fails_with_a_timeout_when_the_events_never_settle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agent_fakes, "SETTLING", 0.05)
    session, _, _ = session_for()
    with pytest.raises(TimeoutError):
        await settle(session, until=lambda events: False)


async def test_a_fake_tree_lists_commits_from_a_real_commit_starting_with_c_from_the_start() -> (
    None
):
    commits = await FakeTree().list_commits("cdae9b8b41fa3f1382313ef189d2e749ad000279", "c2")

    assert [commit.id for commit in commits] == ["c1", "c2"]
