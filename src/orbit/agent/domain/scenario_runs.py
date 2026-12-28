from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

from orbit.agent.domain.scenarios import (
    SETTLED_STATUSES,
    WRITTEN_SCENARIO,
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioRunResult,
    StoredScenario,
    record_scenario_run,
)
from orbit.agent.domain.verification import (
    SCENARIO_SET,
    CheckSet,
    StepVerdict,
    Verdicts,
    VerificationStep,
)
from orbit.protocol import TaskState
from orbit.protocol.scenarios import name_scenario, parse_scenario_name

type UnrecordedReason = Literal["changed", "unfired", "unknown"]

CHANGED_VERSION: Final = "changed"
UNFIRED_VERSION: Final = "unfired"
UNKNOWN_SCENARIO: Final = "unknown"
MAX_HELD_FIRES: Final = 8


@dataclass(frozen=True)
class ScenarioUnrecorded:
    """Why a scenario's verdict was left unrecorded, as the code telemetry notes it by."""

    reason: UnrecordedReason


@dataclass(frozen=True)
class ScenarioVersion:
    """What a scenario was when its run fired: its ``write_attempts``, ``title``, ``sentence``
    and the ``command`` its step runs, which stays out of the ``repr``."""

    write_attempts: int
    title: str
    sentence: str
    command: tuple[str, ...] = field(repr=False)


def capture_version(ready: ScenarioCommand) -> ScenarioVersion:
    scenario = ready.stored.scenario
    return ScenarioVersion(
        scenario.write_attempts, scenario.title, scenario.sentence, ready.command
    )


def capture_versions(ready: Sequence[ScenarioCommand]) -> Mapping[str, ScenarioVersion]:
    """The version of each of ``ready`` as fired, by the name of the step that runs it."""
    return {name_scenario(command.stored.id): capture_version(command) for command in ready}


def is_same_version(snapshot: ScenarioVersion, loaded: LoadedScenario) -> bool:
    """Whether ``loaded`` is still the version ``snapshot`` took; its approval and status may
    have changed."""
    return is_same_state(snapshot, loaded.stored) and loaded.written.command == snapshot.command


def is_same_state(snapshot: ScenarioVersion, stored: StoredScenario) -> bool:
    """Whether ``stored`` is still the version ``snapshot`` took, judged by its state alone: its
    command changes only with its files, and every save of those adds to its ``write_attempts``."""
    scenario = stored.scenario
    return (scenario.write_attempts, scenario.title, scenario.sentence) == (
        snapshot.write_attempts,
        snapshot.title,
        snapshot.sentence,
    )


def record_scenario_version(
    stored: StoredScenario, snapshot: ScenarioVersion, result: ScenarioRunResult
) -> StoredScenario | ScenarioUnrecorded:
    """The state of ``stored`` once ``result`` is recorded for it, left unrecorded as
    :data:`CHANGED_VERSION` when it isn't the version ``snapshot`` took when its run fired."""
    if not is_same_state(snapshot, stored):
        return ScenarioUnrecorded(CHANGED_VERSION)
    return record_scenario_run(stored, result)


@dataclass(frozen=True)
class FiredRun:
    """A run fired with the set whose ``steps`` are these very objects, and the ``versions`` of
    its scenarios then, by step name."""

    steps: tuple[VerificationStep, ...]
    versions: Mapping[str, ScenarioVersion]

    def has_step(self, step: VerificationStep) -> bool:
        return any(held is step for held in self.steps)


@dataclass(frozen=True)
class HeardFire:
    """The ``versions`` a run heard fired, none when it wasn't held, and the runs still ``held``
    once it and every run fired before it are dropped."""

    versions: Mapping[str, ScenarioVersion]
    held: tuple[FiredRun, ...]


def add_fire(
    held: Sequence[FiredRun], fired: FiredRun, going: Sequence[VerificationStep] | None
) -> tuple[FiredRun, ...]:
    """The runs ``held`` once ``fired`` is added after them: only the run going, whose set's steps
    are ``going``, is kept, since a run fired that none took is replaced by ``fired`` and never
    runs, and a run cancelled never ends; at most :data:`MAX_HELD_FIRES` are kept, the latest."""
    kept = tuple(run for run in held if run.steps is going)
    return (*kept, fired)[-MAX_HELD_FIRES:]


def take_heard_fire(held: Sequence[FiredRun], steps: Sequence[VerificationStep]) -> HeardFire:
    """The versions the run of ``steps`` fired, dropping it and every run fired before it, which
    have all ended; none, dropping nothing, when it isn't held."""
    found = next((n for n, fired in enumerate(held) if fired.steps is steps), None)
    if found is None:
        return HeardFire({}, tuple(held))
    return HeardFire(held[found].versions, tuple(held[found + 1 :]))


def find_step_version(held: Sequence[FiredRun], step: VerificationStep) -> ScenarioVersion | None:
    """The version of ``step``'s scenario as the held run whose set has this very ``step``
    fired; none when no run held has it."""
    found = next((fired for fired in held if fired.has_step(step)), None)
    return None if found is None else found.versions.get(step.name)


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


def can_run_scenario(stored: StoredScenario | None) -> bool:
    """Whether a step may run ``stored`` now, as :func:`find_ready_scenarios` would choose it,
    its needs aside."""
    return stored is not None and _is_runnable(stored.scenario)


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


def build_scenario_set(ready: Sequence[ScenarioCommand]) -> CheckSet:
    steps = tuple(
        VerificationStep(name_scenario(command.stored.id), command.command, SCENARIO_SET)
        for command in ready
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


def word_scenario_changed(step: str) -> str:
    return f"Scenario {step} changed since its run fired."
