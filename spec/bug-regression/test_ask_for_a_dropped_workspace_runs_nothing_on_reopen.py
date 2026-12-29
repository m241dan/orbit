from orbit.agent.domain.background_tests import NotInUse
from tests.background_fakes import Runs, background_set, started

FUZZ_OFF = background_set("fuzz", "off")


async def test_an_ask_after_the_workspace_was_dropped_runs_nothing_once_it_is_served_again() -> (
    None
):
    runs = Runs()
    closing = runs.add("a", FUZZ_OFF)
    closing.use = NotInUse()

    async with started(runs):
        await runs.settle()
        runs.workspaces.remove(closing)
        await runs.runs.drop("a")
        runs.runs.ask(closing, ["fuzz"], 8.0)
        await runs.settle()
        reopened = runs.add("a", FUZZ_OFF)
        reopened.use = NotInUse()
        await runs.kick()

    assert runs.rounds.asked() == []
