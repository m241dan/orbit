from datetime import timedelta

from orbit.agent.application.background_runs import BackgroundRuns
from orbit.agent.application.ports import RoundEnd
from orbit.agent.domain.background_tests import ROUND_LENGTH
from orbit.tracing import NoTelemetry
from tests.background_fakes import (
    START,
    FakeClock,
    FakeRounds,
    FakeWorkspace,
    GatedSleep,
    background_set,
)
from tests.waiting import eventually


async def test_a_test_that_finished_on_a_moved_branch_waits_behind_one_that_waited_longer() -> None:
    rounds = FakeRounds()
    clock = FakeClock()
    workspace = FakeWorkspace("a", rounds, background_set("set0"), background_set("set1"))
    runs = BackgroundRuns(lambda: [workspace], clock, GatedSleep(), NoTelemetry())
    runs.cap(1)
    runs.start()
    try:
        await eventually(lambda: len(rounds.going) == 1)
        first = rounds.going[0]
        first.begin("A", START)
        clock.move_on(ROUND_LENGTH - timedelta(minutes=1))
        workspace.commit = "B"
        first.end(RoundEnd("finished", "A"))
        await eventually(lambda: len(rounds.rounds) == 2)
        started = [each.set_name for each in rounds.rounds]
    finally:
        await runs.close()

    assert started == ["set0", "set1"]
