from datetime import timedelta

from orbit.agent.domain.background_tests import word_asked_started
from tests.background_fakes import Runs, background_set, started

FUZZ_OFF = background_set("fuzz", "off")


async def test_an_ask_left_behind_by_its_workspace_runs_nothing_when_it_returns_in_use() -> None:
    runs = Runs()
    gone = runs.add("a", FUZZ_OFF)
    gone.readiness = "read_only"

    async with started(runs):
        runs.runs.ask(gone, ["fuzz"], timedelta(hours=8))
        await runs.settle()
        runs.workspaces.remove(gone)
        await runs.kick()
        back = runs.add("a", FUZZ_OFF)
        await runs.kick()

    assert runs.rounds.asked() == []
    assert gone.notes == [word_asked_started(["fuzz"], timedelta(hours=8))]
    assert back.notes == []
