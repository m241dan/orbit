from orbit.agent.application.ports import RoundEnd
from orbit.agent.domain.background_tests import RESTART_GAP
from orbit.protocol import HabitatChanged
from tests.background_fakes import START, Runs, background_set, started

MUTATION = background_set("mutation")
LANDED = HabitatChanged(workspace_id="a", state="proven", source="builder", digest="sha256:b")


async def test_a_set_finished_before_a_habitat_landing_runs_again_at_the_moved_branch() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.clock.move_on(RESTART_GAP)
        runs.rounds.going[0].end(RoundEnd("finished", "A"))
        await runs.settle()
        workspace.commit = "B"
        runs.runs.hear("a", LANDED)
        await runs.going(1)

    assert len(runs.rounds.rounds) == 2
