from collections.abc import Mapping
from typing import Any

from orbit.agent.application.ports import ReadFailed
from orbit.agent.application.set_runs import SetResult
from orbit.agent.domain.scenarios import (
    LoadedScenario,
    approve_scenario,
    dispute_scenario,
    retire_scenario,
)
from orbit.agent.domain.verification import StepFailed, VerificationStep
from orbit.protocol import SCENARIO_WRITER
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.agent_fakes import FakeStore
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import ScenarioSetRun


class UnreadableStore(FakeStore):
    """A store whose loads of the scenarios in :attr:`unreadable` fail."""

    def __init__(self) -> None:
        super().__init__()
        self.unreadable: set[int] = set()

    async def load_scenario(self, scenario_id: int) -> LoadedScenario | None:
        if scenario_id in self.unreadable:
            raise ReadFailed(f"Couldn't read the scenario S{scenario_id}")
        return await super().load_scenario(scenario_id)


class SettlingSetRun(ScenarioSetRun[UnreadableStore]):
    """Before each step's files are read, every scenario goes through :attr:`settle`, if set,
    and becomes unreadable if :attr:`unreadable` says so."""

    def __init__(self) -> None:
        super().__init__(UnreadableStore())
        self.settle = approve_scenario
        self.unreadable = False

    async def read_hidden_files(self, set_name: str, step: VerificationStep) -> Mapping[str, str]:
        for stored in self.scenarios.stored:
            await self.scenarios.change(stored.id, self.settle)
            if self.unreadable:
                self.store.unreadable.add(stored.id)
        return await super().read_hidden_files(set_name, step)


async def add_approved(run: SettlingSetRun) -> int:
    scenario_id = await run.add()
    await run.scenarios.change(scenario_id, approve_scenario)
    return scenario_id


async def run_set(run: SettlingSetRun) -> SetResult:
    """The result of the first run fired, once it and every run it fired again have ended."""
    run.runs.fire("scenarios")
    await run.ended()
    await quiet_within(1)
    return run.results[0]


def list_writers(run: SettlingSetRun) -> list[str]:
    return [state.task.prompt for state in run.board.tasks if state.task.role == SCENARIO_WRITER]


def read_write_attempts(run: SettlingSetRun, scenario_id: int) -> int | None:
    stored = run.scenarios.find(scenario_id)
    return None if stored is None else stored.scenario.write_attempts


def list_unrun_events(run: SettlingSetRun) -> list[dict[str, Any]]:
    return [
        dict(event.attributes or {})
        for event in run.traced.spans(SpanName.CHECK_SET)[0].events
        if event.name == SpanEventName.SCENARIO_UNRUN
    ]


async def test_an_approved_scenario_whose_workroom_cant_be_made_gets_no_writer() -> None:
    run = SettlingSetRun()
    scenario_id = await add_approved(run)
    attempts = read_write_attempts(run, scenario_id)
    run.no_room_for = {f"S{scenario_id}"}

    result = await run_set(run)

    assert result.verdicts == ((f"S{scenario_id}", "unstarted"),)
    assert list_writers(run) == []
    assert read_write_attempts(run, scenario_id) == attempts
    assert scenario_id not in run.store.scenario_outputs


async def test_an_approved_scenario_whose_files_cant_be_read_gets_no_writer() -> None:
    run = SettlingSetRun()
    scenario_id = await add_approved(run)
    attempts = read_write_attempts(run, scenario_id)
    run.unreadable = True

    result = await run_set(run)

    assert result.verdicts == ((f"S{scenario_id}", "unstarted"),)
    assert list_writers(run) == []
    assert read_write_attempts(run, scenario_id) == attempts
    assert list_unrun_events(run) == [
        {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_VERDICT: "unprepared"}
    ]


async def test_a_scenario_disputed_before_its_step_starts_gets_no_writer() -> None:
    run = SettlingSetRun()
    scenario_id = await add_approved(run)
    run.settle = dispute_scenario

    result = await run_set(run)

    assert result.verdicts == ((f"S{scenario_id}", "unstarted"),)
    assert run.status(scenario_id) == "disputed"
    assert list_writers(run) == []


async def test_a_scenario_retired_before_its_step_starts_gets_no_writer() -> None:
    run = SettlingSetRun()
    scenario_id = await add_approved(run)
    run.settle = retire_scenario

    result = await run_set(run)

    assert result.verdicts == ((f"S{scenario_id}", "unstarted"),)
    assert run.status(scenario_id) == "retired"
    assert list_writers(run) == []


async def test_an_approved_scenario_whose_own_step_cant_start_gets_its_writer() -> None:
    run = SettlingSetRun()
    scenario_id = await add_approved(run)
    run.outcomes = {f"S{scenario_id}": StepFailed("no podman")}

    await run_set(run)

    [writer] = list_writers(run)
    assert writer.startswith(f"Repair hidden scenario S{scenario_id}: ")
