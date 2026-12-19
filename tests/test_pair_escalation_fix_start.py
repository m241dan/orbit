"""A fix of a paired side rechecks its pair as the lane starts it: a pair that escalated while
the fix was being queued ends the fix given up before any agent starts, with a notice, while a
fix of a side whose pair still works starts and runs."""

import asyncio

from orbit.agent.application.ports import Reply
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.contract_changes import ESCALATED_REASON, word_fix_withheld
from orbit.agent.domain.endings import gave_up
from orbit.agent.domain.tools import REVISE_CONTRACT
from orbit.protocol import CODER, PLANNER, AcceptTask, Notice, RunTasks, SendMessage, TurnEndReason
from tests.agent_fakes import Call, FakeStore, Script, Steps, board_of, claims_done, verified
from tests.connection_helpers import say
from tests.pair_fakes import WAIT, Pairing, PausedPairStore, outcome_of, pairing, proposes, side
from tests.waiting import eventually


def revises(replies: list[Reply], store: PausedPairStore) -> Script:
    """A planner's turn revising the one pair's contract, its reply kept in ``replies``."""

    async def turn(call: Call) -> TurnEndReason:
        [pair] = store.pairs.values()
        replies.append(await call(REVISE_CONTRACT, pair_id=pair.id, text="New."))
        return "completed"

    return turn


async def accept_and_run(paired: Pairing) -> None:
    """Have the client accept its side of ``paired``, and the api side run its task."""
    [theirs] = board_of(paired.client.host).tasks
    await outcome_of(paired.client_connection, AcceptTask(task_id=theirs.id))
    await eventually(lambda: paired.pair.state == "working")
    await outcome_of(paired.api_connection, RunTasks())


async def test_a_fix_queued_as_its_pair_escalates_gives_up_before_an_agent_starts() -> None:
    store, replies, api_store = PausedPairStore(), list[Reply](), FakeStore()
    steps = Steps(False, False, False)
    steps.gate = asyncio.Event()
    api = side(
        "api", limits=Limits(contract_revisions=1), store=api_store, verification=verified(steps)
    )
    api.launcher.planner_turns = [proposes([]), revises(replies, store)]
    api.launcher.scripts = [claims_done, claims_done, claims_done]
    paired = await pairing(api=api, client=side("client"), store=store)
    await accept_and_run(paired)
    await eventually(lambda: bool(steps.runs), timeout=WAIT)

    gate = asyncio.Event()
    store.gate = gate
    steps.gate.set()
    await asyncio.wait_for(store.held.wait(), WAIT)
    await say(paired.api_connection, "again", SendMessage(agent=PLANNER, text="Revise it."))
    await eventually(lambda: bool(replies), timeout=WAIT)
    gate.set()

    pair, task_id = paired.pair, paired.pair.provider.task_id
    board = board_of(api.host)
    await eventually(lambda: len(board.list_fixes(task_id)) == 2, timeout=WAIT)
    fix = board.list_fixes(task_id)[1]
    await eventually(lambda: board.get(fix.id).status == "gave_up", timeout=WAIT)
    assert board.get(fix.id).reason == gave_up(ESCALATED_REASON)[0]
    assert [launch.agent.role for launch in api.launcher.launches].count(CODER) == 1
    withheld = Notice(message=word_fix_withheld(task_id, pair))
    # The log is written in the background, so the notice may land there after the fix ends.
    await eventually(
        lambda: withheld in [envelope.payload for envelope in api_store.logged], timeout=WAIT
    )
    await paired.close()


async def test_a_fix_of_a_side_whose_pair_still_works_starts() -> None:
    steps = Steps(False, False, True, True)
    api = side("api", verification=verified(steps))
    api.launcher.scripts = [claims_done, claims_done]
    paired = await pairing(api=api, client=side("client"))

    await accept_and_run(paired)

    task_id = paired.pair.provider.task_id
    board = board_of(api.host)
    await eventually(lambda: len(board.list_fixes(task_id)) == 2, timeout=WAIT)
    fix = board.list_fixes(task_id)[1]
    await eventually(lambda: board.get(fix.id).status == "completed", timeout=WAIT)
    assert [launch.agent.role for launch in api.launcher.launches].count(CODER) == 2
    await paired.close()
