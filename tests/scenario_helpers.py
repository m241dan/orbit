from orbit.agent.application.scenarios import Scenarios
from orbit.agent.domain.scenarios import Scenario, ScenarioFiles, StoredScenario


async def add_scenario(scenarios: Scenarios, scenario: Scenario) -> StoredScenario:
    added = await scenarios.add(scenario)
    assert isinstance(added, StoredScenario)
    return added


async def add_written_scenario(
    scenarios: Scenarios, scenario: Scenario, written: ScenarioFiles
) -> StoredScenario:
    """Add ``scenario`` to ``scenarios`` and save ``written`` as its files and command."""
    added = await add_scenario(scenarios, scenario)
    saved = await scenarios.save_files(added.id, written)
    assert isinstance(saved, StoredScenario)
    return saved
