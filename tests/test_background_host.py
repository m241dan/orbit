import asyncio
from datetime import timedelta

from orbit.agent.application.check_slots import CheckSlots
from orbit.agent.application.ports import RoundEnd, RoundRequest, RoundStart
from orbit.agent.application.verifier import Verification
from orbit.agent.domain.background_tests import ROUND_OVERTIME
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal
from tests.agent_fakes import NO_TREE, START, Steps, session_for
from tests.habitat_hosts import detection_of
from tests.round_fakes import FakeSleep, Starts

REQUEST = RoundRequest(
    "ws", "fast", (VerificationStep("Smoke", ("smoke",)),), timedelta(minutes=30)
)


async def test_a_round_starts_while_another_run_holds_the_only_check_slot() -> None:
    steps = Steps(True)
    sleep = FakeSleep()
    session, _, _ = session_for(verification=Verification(steps), clock=lambda: START, sleep=sleep)
    session.start_background()
    await detection_of(session).wait_detected()
    session.check_slots = CheckSlots(1)
    starts = Starts()

    assert await session.check_slots.acquire("other-workspace", "s", "t1")
    async with asyncio.timeout(5):
        ended = await session.run_background_round(REQUEST, starts)
    taken = session.check_slots.taken
    session.check_slots.release()
    await session.close()

    assert ended == RoundEnd("finished", "base")
    assert starts.heard == [RoundStart("base", START)]
    assert (steps.runs, taken) == (["Smoke"], 1)
    assert sleep.lengths == [REQUEST.length + ROUND_OVERTIME]


async def test_a_round_in_a_workspace_that_isnt_a_repository_is_broken_unstarted() -> None:
    session, _, _ = session_for(tree=NO_TREE)
    starts = Starts()

    ended = await session.run_background_round(REQUEST, starts)
    await session.close()

    assert ended == RoundEnd("broken", None, word_work_refusal(NOT_A_REPOSITORY))
    assert starts.heard == []
