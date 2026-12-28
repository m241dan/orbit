import sys
from collections.abc import Mapping
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.domain.scenarios import approve_scenario, retire_scenario
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import SCENARIO_WRITER
from tests.agent_fakes import FakeStore
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.scenario_helpers import SCENARIO, ScenarioSetRun


class RetiringSetRun(ScenarioSetRun[FakeStore]):
    async def read_hidden_files(self, set_name: str, step: VerificationStep) -> Mapping[str, str]:
        for stored in self.scenarios.stored:
            await self.scenarios.change(stored.id, retire_scenario)
        return await super().read_hidden_files(set_name, step)


async def test_a_scenario_retired_before_its_step_starts_gets_no_writer_to_repair_it() -> None:
    run = RetiringSetRun(FakeStore())
    scenario_id = await run.add(SCENARIO)
    await run.scenarios.change(scenario_id, approve_scenario)

    run.runs.fire("scenarios")
    await run.ended()

    [result] = run.results
    assert dict(result.verdicts)[f"S{scenario_id}"] == "unstarted"
    assert run.status(scenario_id) == "retired"
    writers = [state.task.prompt for state in run.board.tasks if state.task.role == SCENARIO_WRITER]
    assert writers == []
