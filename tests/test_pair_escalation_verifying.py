"""A pair escalating while orbit verifies one side's work: that side is named verifying, and
when its verification then fails, no fix of it is queued, as one would run unpaired; a notice
says so instead. The same holds for a fix of a side's task, verifying as the pair escalates."""

import asyncio

from orbit.agent.application.ports import ContainerPlace, Reply
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.contract_changes import (
    EscalationEnds,
    word_escalated,
    word_escalation_notice,
    word_fix_withheld,
)
from orbit.agent.domain.tools import REVISE_CONTRACT
from orbit.agent.domain.verification import StepOutcome, VerificationStep
from orbit.protocol import CODER, PLANNER, AcceptTask, Notice, RunTasks, SendMessage, TurnEndReason
from tests.agent_fakes import (
    STEP,
    Call,
    FakeStore,
    Script,
    Steps,
    board_of,
    checking,
    claims_done,
    verified,
)
from tests.connection_helpers import say
from tests.pair_fakes import WAIT, FakePairStore, outcome_of, pairing, proposes, side
from tests.waiting import eventually


def revises(replies: list[Reply], store: FakePairStore) -> Script:
    """A planner's turn revising the one pair's contract, its reply kept in ``replies``."""

    async def turn(call: Call) -> TurnEndReason:
        [pair] = store.pairs.values()
        replies.append(await call(REVISE_CONTRACT, pair_id=pair.id, text="New."))
        return "completed"

    return turn


async def test_a_side_verifying_as_its_pair_escalates_gets_no_fix_when_its_checks_fail() -> None:
    store, replies, api_store = FakePairStore(), list[Reply](), FakeStore()
    steps = Steps(False, False, False)
    steps.gate = asyncio.Event()
    api = side(
        "api",
        limits=Limits(contract_revisions=1),
        store=api_store,
        verification=verified(steps),
    )
    api.launcher.planner_turns = [proposes([]), revises(replies, store)]
    api.launcher.scripts = [claims_done, claims_done, claims_done]
    paired = await pairing(api=api, client=side("client"), store=store)
    [theirs] = board_of(paired.client.host).tasks
    await outcome_of(paired.client_connection, AcceptTask(task_id=theirs.id))
    await eventually(lambda: paired.pair.state == "working")
    await outcome_of(paired.api_connection, RunTasks())
    await eventually(lambda: bool(steps.runs), timeout=WAIT)

    await say(paired.api_connection, "again", SendMessage(agent=PLANNER, text="Revise it."))
    await eventually(lambda: bool(replies), timeout=WAIT)
    steps.gate.set()

    pair, task_id = paired.pair, paired.pair.provider.task_id
    withheld = Notice(message=word_fix_withheld(task_id, pair))
    await eventually(
        lambda: withheld in [envelope.payload for envelope in api_store.logged], timeout=WAIT
    )
    board = board_of(api.host)
    ends = EscalationEnds("verifying", "given_up")
    assert replies == [Reply(word_escalated(pair, ends), is_error=True)]
    assert board.get(task_id).status == "unverified"
    assert board.list_fixes(task_id) == (board.get(task_id),)
    assert [launch.agent.role for launch in api.launcher.launches].count(CODER) == 1
    notice = Notice(message=word_escalation_notice(pair, ends))
    assert notice in [envelope.payload for envelope in api_store.logged]
    await paired.close()


class GatedAfter:
    """A step runner passing runs to ``steps``, holding each run after the first ``free`` until
    ``gate`` is set."""

    def __init__(self, steps: Steps, free: int) -> None:
        self.steps = steps
        self.free = free
        self.gate = asyncio.Event()

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if len(self.steps.runs) >= self.free:
            await self.gate.wait()
        return await self.steps(step, root, place)


async def test_a_fix_of_a_side_verifying_as_its_pair_escalates_gets_no_fix_when_it_fails() -> None:
    store, replies, api_store = FakePairStore(), list[Reply](), FakeStore()
    steps = Steps(False, False, False, False)
    # The side's own task takes the first two runs, before its fix verifies.
    runner = GatedAfter(steps, 2)
    api = side(
        "api",
        limits=Limits(contract_revisions=1),
        store=api_store,
        verification=checking((STEP,), runner),
    )
    api.launcher.planner_turns = [proposes([]), revises(replies, store)]
    api.launcher.scripts = [claims_done, claims_done, claims_done]
    paired = await pairing(api=api, client=side("client"), store=store)
    [theirs] = board_of(paired.client.host).tasks
    await outcome_of(paired.client_connection, AcceptTask(task_id=theirs.id))
    await eventually(lambda: paired.pair.state == "working")
    await outcome_of(paired.api_connection, RunTasks())
    pair, task_id = paired.pair, paired.pair.provider.task_id
    board = board_of(api.host)
    await eventually(lambda: len(board.list_fixes(task_id)) == 2, timeout=WAIT)
    fix = board.list_fixes(task_id)[1]
    await eventually(lambda: board.get(fix.id).status == "verifying", timeout=WAIT)

    await say(paired.api_connection, "again", SendMessage(agent=PLANNER, text="Revise it."))
    await eventually(lambda: bool(replies), timeout=WAIT)
    runner.gate.set()

    withheld = Notice(message=word_fix_withheld(fix.id, pair))
    await eventually(
        lambda: withheld in [envelope.payload for envelope in api_store.logged], timeout=WAIT
    )
    assert board.get(task_id).status == "unverified"
    assert board.get(fix.id).status == "unverified"
    assert board.list_fixes(fix.id) == (board.get(fix.id),)
    assert [launch.agent.role for launch in api.launcher.launches].count(CODER) == 2
    await paired.close()
