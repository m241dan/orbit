"""A pair escalating while one side's coder runs and the other side's work waits in its lane: the
running task is given up and its agent stopped, and the waiting fix is given up too, so it never
starts unpaired, and the planner and both workspaces are told both were given up; a coder launched
on a side's task that hasn't called orbit yet is stopped too, and a fix waiting for the habitat
has its wait dropped, so the lane runs its next task."""

import asyncio
from datetime import UTC, datetime

from orbit.agent.application.ports import Reply
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.contract_changes import (
    ESCALATED_REASON,
    EscalationEnds,
    word_escalated,
    word_escalation_notice,
)
from orbit.agent.domain.endings import gave_up
from orbit.agent.domain.tools import NEEDS_HABITAT, PEER_TOOLS, REVISE_CONTRACT
from orbit.protocol import (
    CODER,
    PLANNER,
    AcceptTask,
    AddTask,
    CommandAccepted,
    Notice,
    RunTasks,
    SendMessage,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROLES,
    Call,
    FakeStore,
    Script,
    board_of,
    chats,
    claims_done,
    turns_of,
    with_orbit_tools,
)
from tests.connection_helpers import say
from tests.pair_fakes import (
    WAIT,
    FakePairStore,
    Pairing,
    outcome_of,
    pairing,
    proposes,
    side,
    wait_for,
)
from tests.waiting import eventually

BOTH = EscalationEnds("given_up", "given_up")
BRIEF_GRACE = 0.01
"""How long, in seconds, an agent that works on until it's stopped is given to exit."""
WITHOUT_PEER_TOOLS = {
    **ROLES,
    CODER: with_orbit_tools(
        ROLES[CODER],
        tuple(tool for tool in ROLES[CODER].tools.orbit if tool not in PEER_TOOLS),
    ),
}
"""The built-in roles, the coder's granted no peer tools, so a coder launched on a side's task
finds no pairing and is known as the pair's work only by its task."""


def holds(started: asyncio.Event) -> Script:
    """A coder that fetches its task, then works on until orbit stops it."""

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        started.set()
        await asyncio.Event().wait()
        return "completed"

    return script


def gated(started: asyncio.Event) -> Script:
    """A coder that is launched, then waits before its first call to orbit until orbit stops
    it."""

    async def script(call: Call) -> TurnEndReason:
        started.set()
        await asyncio.Event().wait()
        await call("get_task")
        return "completed"

    return script


async def asks_habitat(call: Call) -> TurnEndReason:
    """A coder that fetches its task and asks the habitat for a program."""
    await call("get_task")
    await call(NEEDS_HABITAT, needs=["protoc"], reason="It compiles .proto files.")
    return "completed"


def revises(replies: list[Reply], store: FakePairStore) -> Script:
    """A planner's turn revising the one pair's contract, its reply kept in ``replies``."""

    async def turn(call: Call) -> TurnEndReason:
        [pair] = store.pairs.values()
        replies.append(await call(REVISE_CONTRACT, pair_id=pair.id, text="New."))
        return "completed"

    return turn


def queue_fix(paired: Pairing) -> str:
    """Leave the consumer's task unverified with a fix of it waiting in its lane; returns the
    fix's id."""
    board = board_of(paired.client.host)
    task_id = paired.pair.consumer.task_id
    board.finish(task_id, "unverified", datetime(2026, 12, 18, tzinfo=UTC))
    return board.add(TaskSpec(prompt="Fix the list.", role=CODER), fixes=task_id)


def status_of(paired: Pairing, fix_id: str) -> list[tuple[str, str]]:
    """The status and full reason of the provider's task and of the consumer's fix."""
    api, client = board_of(paired.api.host), board_of(paired.client.host)
    states = (api.get(paired.pair.provider.task_id), client.get(fix_id))
    return [(state.status, state.reason_detail) for state in states]


async def test_an_escalation_gives_up_a_running_side_and_a_fix_waiting_in_the_others_lane() -> None:
    store, replies, started = FakePairStore(), list[Reply](), asyncio.Event()
    api_store, client_store = FakeStore(), FakeStore()
    one = Limits(contract_revisions=1)
    api = side("api", limits=one, store=api_store, exit_grace=BRIEF_GRACE)
    client = side("client", store=client_store)
    api.launcher.planner_turns = [proposes([]), revises(replies, store)]
    api.launcher.scripts = [holds(started)]
    paired = await pairing(api=api, client=client, store=store)
    [theirs] = board_of(client.host).tasks
    await outcome_of(paired.client_connection, AcceptTask(task_id=theirs.id))
    await eventually(lambda: paired.pair.state == "working")
    await outcome_of(paired.api_connection, RunTasks())
    await wait_for(started)
    fix_id = queue_fix(paired)

    await say(paired.api_connection, "again", SendMessage(agent=PLANNER, text="Revise it."))

    given_up = ("gave_up", ESCALATED_REASON)
    await eventually(lambda: status_of(paired, fix_id) == [given_up, given_up], timeout=WAIT)
    ran = await outcome_of(paired.client_connection, RunTasks())
    pair = paired.pair
    assert isinstance(ran, CommandAccepted)
    assert replies == [Reply(word_escalated(pair, BOTH), is_error=True)]
    assert board_of(client.host).get(fix_id).reason == gave_up(ESCALATED_REASON)[0]
    assert [launch.agent.role for launch in client.launcher.launches] == []
    notice = Notice(message=word_escalation_notice(pair, BOTH))
    for kept in (api_store, client_store):
        assert notice in [envelope.payload for envelope in kept.logged]
    await paired.close()


async def test_an_escalation_stops_a_coder_on_a_side_with_no_pairing_before_its_first_call() -> (
    None
):
    store, replies, started = FakePairStore(), list[Reply](), asyncio.Event()
    one = Limits(contract_revisions=1)
    api = side("api", limits=one, roles=WITHOUT_PEER_TOOLS, exit_grace=BRIEF_GRACE)
    api.launcher.planner_turns = [proposes([]), revises(replies, store)]
    api.launcher.scripts = [gated(started)]
    paired = await pairing(api=api, store=store)
    [theirs] = board_of(paired.client.host).tasks
    await outcome_of(paired.client_connection, AcceptTask(task_id=theirs.id))
    await eventually(lambda: paired.pair.state == "working")
    await outcome_of(paired.api_connection, RunTasks())
    await wait_for(started)

    await say(paired.api_connection, "again", SendMessage(agent=PLANNER, text="Revise it."))

    board, provider_id = board_of(api.host), paired.pair.provider.task_id
    await eventually(lambda: board.get(provider_id).status == "gave_up", timeout=WAIT)
    assert board.get(provider_id).reason_detail == ESCALATED_REASON
    assert replies == [Reply(word_escalated(paired.pair, BOTH), is_error=True)]
    await paired.close()


async def test_an_escalation_drops_the_habitat_wait_of_a_fix_it_gives_up() -> None:
    store, replies = FakePairStore(), list[Reply]()
    one = Limits(contract_revisions=1)
    api = side("api", limits=one)
    client = side("client")
    api.launcher.planner_turns = [proposes([]), revises(replies, store)]
    # The coder asking, the habitat's builder proposing nothing, then the next task's coder.
    client.launcher.scripts = [asks_habitat, chats, claims_done]
    paired = await pairing(api=api, client=client, store=store)
    [theirs] = board_of(client.host).tasks
    await outcome_of(paired.client_connection, AcceptTask(task_id=theirs.id))
    await eventually(lambda: paired.pair.state == "working")
    fix_id = queue_fix(paired)
    await outcome_of(paired.client_connection, AddTask(task=TaskSpec(prompt="Add a flag.")))
    next_id = board_of(client.host).tasks[-1].id
    await outcome_of(paired.client_connection, RunTasks())
    await eventually(lambda: turns_of(client.host).paused is not None, timeout=WAIT)

    await say(paired.api_connection, "again", SendMessage(agent=PLANNER, text="Revise it."))

    board = board_of(client.host)
    await eventually(lambda: board.get(next_id).status == "completed", timeout=WAIT)
    assert (board.get(fix_id).status, board.get(fix_id).reason_detail) == (
        "gave_up",
        ESCALATED_REASON,
    )
    assert turns_of(client.host).paused is None
    await paired.close()
