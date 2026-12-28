from collections.abc import Collection, Sequence

from orbit.agent.domain.scenarios import (
    SETTLED_STATUSES,
    WRITTEN_SCENARIO,
    LoadedScenario,
    Scenario,
    ScenarioRunResult,
    StoredScenario,
    name_scenario,
    parse_scenario_name,
)
from orbit.agent.domain.verification import (
    SCENARIO_SET,
    CheckSet,
    StepVerdict,
    VerificationStep,
)
from orbit.protocol import TaskState

Verdicts = Sequence[tuple[str, StepVerdict]]


def find_ready_scenarios(
    scenarios: Sequence[StoredScenario], landed: Collection[str], removed: Collection[str]
) -> tuple[StoredScenario, ...]:
    """The ``scenarios`` that can run: unsettled, their files and command saved, and every need not
    ``removed`` ``landed``, at least one need being left."""
    return tuple(
        stored
        for stored in scenarios
        if _is_runnable(stored.scenario) and _has_landed(stored.scenario, landed, removed)
    )


def _is_runnable(scenario: Scenario) -> bool:
    return scenario.status not in SETTLED_STATUSES and scenario.writing == WRITTEN_SCENARIO


def _has_landed(scenario: Scenario, landed: Collection[str], removed: Collection[str]) -> bool:
    kept = tuple(need for need in scenario.needs if need not in removed)
    return bool(kept) and all(need in landed for need in kept)


def list_landed_tasks(tasks: Sequence[TaskState]) -> frozenset[str]:
    return frozenset(
        state.id for state in tasks if state.status == "completed" and state.commit is not None
    )


def list_removed_needs(
    scenarios: Sequence[StoredScenario], tasks: Sequence[TaskState]
) -> frozenset[str]:
    """The needs of ``scenarios`` that name no task of ``tasks``, as a task removed from the
    board does."""
    held = {state.id for state in tasks}
    return frozenset(
        need for stored in scenarios for need in stored.scenario.needs if need not in held
    )


def build_scenario_set(ready: Sequence[LoadedScenario]) -> CheckSet:
    steps = tuple(
        VerificationStep(name_scenario(loaded.stored.id), loaded.written.command, SCENARIO_SET)
        for loaded in ready
    )
    return CheckSet(SCENARIO_SET, steps, "reports", "hidden")


def read_scenario_verdicts(verdicts: Verdicts) -> tuple[tuple[int, ScenarioRunResult], ...]:
    """The result of each scenario step of ``verdicts`` that passed or failed, by its scenario's
    id; a step killed or unstarted gives none."""
    return tuple(
        (scenario_id, verdict)
        for scenario_id, verdict in _read_ids(verdicts)
        if verdict == "passed" or verdict == "failed"
    )


def list_unrun_scenarios(verdicts: Verdicts) -> tuple[tuple[int, StepVerdict], ...]:
    return tuple(
        (scenario_id, verdict)
        for scenario_id, verdict in _read_ids(verdicts)
        if verdict == "killed" or verdict == "unstarted"
    )


def _read_ids(verdicts: Verdicts) -> tuple[tuple[int, StepVerdict], ...]:
    return tuple(
        (scenario_id, verdict)
        for name, verdict in verdicts
        if (scenario_id := parse_scenario_name(name)) is not None
    )


def word_scenario_files_unread(step: str) -> str:
    return f"No scenario {step} to run is held."
