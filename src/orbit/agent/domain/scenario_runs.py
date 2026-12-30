from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Final, Literal, assert_never

from orbit.agent.domain.proofs import ALREADY_FIXED, find_carrying_tasks
from orbit.agent.domain.scenarios import (
    SETTLED_STATUSES,
    WRITTEN_SCENARIO,
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioRunResult,
    ScenarioStatus,
    StoredScenario,
    record_scenario_run,
)
from orbit.agent.domain.verification import (
    SCENARIO_SET,
    CheckSet,
    Killed,
    StepFailure,
    StepVerdict,
    Verdicts,
    VerificationStep,
    trim_output,
)
from orbit.protocol import APPROVED_SCENARIO, FAILING_SCENARIO, TaskState
from orbit.protocol.scenarios import name_scenario, parse_scenario_name

type UnrecordedReason = Literal["changed", "unfired", "unknown"]

type RunVerdict = StepVerdict | Literal["unprepared"]
"""How a scenario's step came out, ``unprepared`` when it didn't start because orbit couldn't
prepare its files or its workroom."""

CHANGED_VERSION: Final = "changed"
UNFIRED_VERSION: Final = "unfired"
UNKNOWN_SCENARIO: Final = "unknown"
MAX_HELD_FIRES: Final = 8
MAX_ASKED_VERSIONS: Final = 8
SCENARIO_SEED_VARIABLE: Final = "ORBIT_SCENARIO_SEED"
SCENARIO_SEED_BITS: Final = 64


@dataclass(frozen=True)
class ScenarioUnrecorded:
    """Why a scenario's verdict was left unrecorded, as the code telemetry notes it by."""

    reason: UnrecordedReason


@dataclass(frozen=True)
class ScenarioVersion:
    """What a scenario was when its run fired: its ``write_attempts``, ``title``, ``sentence``,
    the ``command`` its step runs, which stays out of the ``repr``, and the ``seed`` its step is
    given."""

    write_attempts: int
    title: str
    sentence: str
    command: tuple[str, ...] = field(repr=False)
    seed: int


def capture_version(ready: ScenarioCommand, seed: int) -> ScenarioVersion:
    scenario = ready.stored.scenario
    return ScenarioVersion(
        scenario.write_attempts, scenario.title, scenario.sentence, ready.command, seed
    )


def capture_versions(
    ready: Sequence[ScenarioCommand], seeds: Mapping[int, int]
) -> Mapping[str, ScenarioVersion]:
    """The version of each of ``ready`` as fired, by the name of the step that runs it, with the
    seed ``seeds`` gives its scenario's id, which names every one of them."""
    return {
        name_scenario(command.stored.id): capture_version(command, seeds[command.stored.id])
        for command in ready
    }


def choose_seeds(
    ready: Sequence[ScenarioCommand], asked: Mapping[int, ScenarioVersion], drawn: Iterator[int]
) -> Mapping[int, int]:
    """The seed of each of ``ready``, by its scenario's id: the one its run fired with for a
    failure ``asked`` to confirm, so the confirmation reproduces it, else the next of ``drawn``,
    taken only for those."""
    return {
        command.stored.id: _choose_seed(asked.get(command.stored.id), drawn) for command in ready
    }


def _choose_seed(asked: ScenarioVersion | None, drawn: Iterator[int]) -> int:
    return next(drawn) if asked is None else asked.seed


def list_seed_variables(seed: int) -> Mapping[str, str]:
    """The variables of a scenario's sealed step given ``seed``: only the seed, in decimal."""
    return {SCENARIO_SEED_VARIABLE: str(seed)}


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


def merge_due_fire(
    held: Sequence[FiredRun], fired: FiredRun, due: Sequence[VerificationStep] | None
) -> FiredRun:
    """The run to fire in place of ``fired``: it with the steps it lacks of the held run still
    due, whose set's steps are ``due``, and their versions as that run fired, since ``fired``
    replaces it before any run takes it; ``fired`` itself when no held run is due."""
    found = next((run for run in held if run.steps is due), None)
    return fired if found is None else _carry_steps(found, fired)


def _carry_steps(found: FiredRun, fired: FiredRun) -> FiredRun:
    names = {step.name for step in fired.steps}
    carried = tuple(step for step in found.steps if step.name not in names)
    versions = {name: version for name, version in found.versions.items() if name not in names}
    return FiredRun((*fired.steps, *carried), {**versions, **fired.versions})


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


def find_running_scenarios(
    held: Sequence[FiredRun], live: Sequence[Sequence[VerificationStep]]
) -> frozenset[int]:
    """The ids of the scenarios the ``held`` runs whose set's steps are one of ``live`` run: the
    run going's and the run due's, for a run fired that none took never runs."""
    return frozenset(
        scenario_id
        for fired in held
        if any(fired.steps is steps for steps in live)
        for name in fired.versions
        if (scenario_id := parse_scenario_name(name)) is not None
    )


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


def has_landed_work(state: TaskState) -> bool:
    return state.status == "completed" and (
        state.commit is not None or state.reason == ALREADY_FIXED
    )


def list_landed_tasks(tasks: Sequence[TaskState]) -> frozenset[str]:
    by_id = {state.id: state for state in tasks}
    return frozenset(
        fixed
        for state in tasks
        if has_landed_work(state)
        for fixed in find_carrying_tasks(state.id, by_id.get)
        if by_id[fixed].status == "completed"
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


def list_unrun_scenarios(
    verdicts: Verdicts, unprepared: Collection[str]
) -> tuple[tuple[int, RunVerdict], ...]:
    return tuple(
        (scenario_id, verdict)
        for scenario_id, verdict in read_scenario_steps(verdicts, unprepared)
        if not is_run_result(verdict)
    )


def is_run_result(verdict: RunVerdict) -> bool:
    """Whether ``verdict`` is a run's result, a pass or a failure, rather than a step unrun:
    killed, unstarted or unprepared."""
    return verdict in ("passed", "failed")


@dataclass(frozen=True)
class Confirmation:
    """A scenario's failure held to confirm: the ``version`` asked for, and the ``steps`` of the
    set of the run fired to confirm it, the very objects."""

    version: ScenarioVersion
    steps: tuple[VerificationStep, ...]


type Confirmations = Mapping[int, Confirmation]
"""The scenarios whose failure is held to confirm, by id."""


def ask_confirmations(asked: Mapping[int, ScenarioVersion], run: FiredRun) -> Confirmations:
    """The confirmations ``run`` takes on of those ``asked``, by id with the version each is asked
    for: only those it fired that very version of, so a scenario rewritten since isn't held."""
    return {
        scenario_id: Confirmation(version, run.steps)
        for scenario_id, version in asked.items()
        if run.versions.get(name_scenario(scenario_id)) == version
    }


def ask_due_confirmations(
    held: Confirmations, due: Sequence[VerificationStep] | None, ready: Sequence[ScenarioCommand]
) -> Mapping[int, ScenarioVersion]:
    """The versions a fire taking on the run due, whose set's steps are ``due``, asks to confirm:
    those ``held`` asks of that very run, so each keeps its seed and stays held on the run merged,
    but not one of ``ready`` rewritten since, which draws afresh."""
    commands = {command.stored.id: command for command in ready}
    return {
        scenario_id: confirmation.version
        for scenario_id, confirmation in held.items()
        if confirmation.steps is due
        and _is_unchanged(commands.get(scenario_id), confirmation.version)
    }


def _is_unchanged(command: ScenarioCommand | None, version: ScenarioVersion) -> bool:
    return command is None or capture_version(command, version.seed) == version


def hold_confirmations(
    held: Confirmations, heard: Collection[int], asked: Confirmations, fired: Sequence[FiredRun]
) -> Confirmations:
    """The confirmations held next: those of ``held`` and ``asked`` whose scenario a run just
    ``heard`` didn't run, each only while the run fired to confirm it is still one of ``fired``,
    so one whose run was heard, replaced or cancelled is let go."""
    runs = [run.steps for run in fired]
    return {
        scenario_id: confirmation
        for scenario_id, confirmation in {**held, **asked}.items()
        if scenario_id not in heard and any(confirmation.steps is steps for steps in runs)
    }


type AskedVersions = Mapping[int, tuple[ScenarioVersion, ...]]
"""The versions of each scenario already asked to confirm a failure, by id, the latest last."""


def ask_versions(asked: AskedVersions, versions: Mapping[int, ScenarioVersion]) -> AskedVersions:
    """The versions ``asked`` once ``versions`` are asked to confirm too: a scenario's earlier
    versions stay only while they're written as its new one is, so a rewrite starts afresh, and
    at most :data:`MAX_ASKED_VERSIONS` of them, the latest."""
    added = {
        scenario_id: _ask_version(asked.get(scenario_id, ()), version)
        for scenario_id, version in versions.items()
    }
    return {**asked, **added}


def _ask_version(
    held: tuple[ScenarioVersion, ...], version: ScenarioVersion
) -> tuple[ScenarioVersion, ...]:
    kept = tuple(found for found in held if replace(found, seed=version.seed) == version)
    return (*kept, version)[-MAX_ASKED_VERSIONS:]


def drop_asked_versions(asked: AskedVersions, scenario_ids: Collection[int]) -> AskedVersions:
    return {
        scenario_id: versions
        for scenario_id, versions in asked.items()
        if scenario_id not in scenario_ids
    }


def is_confirming(
    held: Confirmations, asked: AskedVersions, scenario_id: int, snapshot: ScenarioVersion
) -> bool:
    """Whether a run of ``snapshot`` of the scenario ``scenario_id`` confirms its failure: it is
    the version ``held`` asks a confirmation for, or one ``asked`` already asked to confirm, as
    each version is asked at most once, even when its confirmation's hold was let go."""
    found = held.get(scenario_id)
    return (found is not None and found.version == snapshot) or snapshot in asked.get(
        scenario_id, ()
    )


@dataclass(frozen=True)
class Record:
    """Record ``result`` as the scenario's status."""

    result: ScenarioRunResult


@dataclass(frozen=True)
class Confirm:
    """Run the scenario once more before its failure counts."""


@dataclass(frozen=True)
class Repair:
    """Send the scenario back to its writer, as its run couldn't start."""


@dataclass(frozen=True)
class Ignore:
    """Leave the scenario as it is."""


type RunNext = Record | Confirm | Repair | Ignore


def decide_run(stored: StoredScenario, verdict: RunVerdict, confirming: bool) -> RunNext:
    """What follows ``stored``'s step coming out as ``verdict``: nothing for a scenario no step
    may run now, as one settled since its run fired; a failure counts only once a second run
    confirms it, the ``confirming`` one or an earlier, which left it failing; a step that
    couldn't start goes back to the writer, if the scenario is approved, but not one orbit
    couldn't prepare."""
    return _decide_verdict(stored, verdict, confirming) if can_run_scenario(stored) else Ignore()


def _decide_verdict(stored: StoredScenario, verdict: RunVerdict, confirming: bool) -> RunNext:
    match verdict:
        case "passed":
            return Record("passed")
        case "failed":
            return _decide_failure(stored, confirming)
        case "unstarted":
            return _decide_unstarted(stored)
        case "killed" | "unprepared":
            return Ignore()
        case unexpected:
            assert_never(unexpected)


def _decide_unstarted(stored: StoredScenario) -> RunNext:
    return Repair() if stored.scenario.approval == APPROVED_SCENARIO else Ignore()


def _decide_failure(stored: StoredScenario, confirming: bool) -> RunNext:
    if confirming or stored.scenario.status == FAILING_SCENARIO:
        return Record("failed")
    return Confirm()


type UnfinishedVerdict = Literal["killed", "unprepared"]
"""How a scenario's step came out without a result or a repair: killed after its retries, or
unprepared by orbit."""


@dataclass(frozen=True)
class UnfinishedRun:
    """A scenario's run of ``snapshot`` whose step came out ``verdict`` while the scenario was
    ``status``."""

    verdict: UnfinishedVerdict
    status: ScenarioStatus
    snapshot: ScenarioVersion


type UnfinishedRuns = Mapping[int, UnfinishedRun]


def note_unfinished_run(
    runs: UnfinishedRuns,
    stored: StoredScenario,
    verdict: RunVerdict,
    snapshot: ScenarioVersion,
) -> UnfinishedRuns:
    """The ``runs`` once ``stored``'s step, of a run of ``snapshot``, came out ``verdict``: noted
    as ``stored``'s unfinished run when it was killed or unprepared while ``stored`` may run and is
    still that version, and ``stored``'s note dropped otherwise."""
    kept = drop_unfinished_runs(runs, (stored.id,))
    match verdict:
        case "killed" | "unprepared" if can_run_scenario(stored) and is_same_state(
            snapshot, stored
        ):
            return {**kept, stored.id: UnfinishedRun(verdict, stored.scenario.status, snapshot)}
        case _:
            return kept


def drop_unfinished_runs(runs: UnfinishedRuns, scenario_ids: Collection[int]) -> UnfinishedRuns:
    return {
        scenario_id: run for scenario_id, run in runs.items() if scenario_id not in scenario_ids
    }


def find_unfinished_runs(
    runs: UnfinishedRuns, scenarios: Sequence[StoredScenario]
) -> Mapping[int, UnfinishedVerdict]:
    """How the unfinished run ``runs`` notes of each of ``scenarios`` came out, by id, for those
    still the status and version they were when it did."""
    return {
        stored.id: run.verdict
        for stored in scenarios
        if (run := runs.get(stored.id)) is not None and _is_unchanged_since(run, stored)
    }


def _is_unchanged_since(run: UnfinishedRun, stored: StoredScenario) -> bool:
    return stored.scenario.status == run.status and is_same_state(run.snapshot, stored)


def is_confirmed_failure(stored: StoredScenario, result: ScenarioRunResult) -> bool:
    """Whether ``result``, recorded for ``stored``, is a confirmed failure that counts: a failure
    is recorded only once a second run confirmed it, by the confirming run or a later one finding
    it still failing, and counts for an approved scenario; a draft's is only shown."""
    return result == "failed" and stored.scenario.approval == APPROVED_SCENARIO


type Steadiness = Literal["steady", "flaky"]


@dataclass(frozen=True)
class RecordedRun:
    """What follows a result recorded: the ``output`` to keep as the scenario's last, none for a
    pass, and its ``steadiness``, ``flaky`` for a pass of a run confirming a failure."""

    output: str | None
    steadiness: Steadiness


def read_recorded_run(
    result: ScenarioRunResult, output: str | None, confirming: bool
) -> RecordedRun:
    """What follows ``result`` recorded, with its step's ``output``, from a run ``confirming`` a
    failure or not."""
    if result == "failed":
        return RecordedRun(output, "steady")
    return RecordedRun(None, "flaky" if confirming else "steady")


def read_scenario_outputs(failures: Sequence[StepFailure | Killed]) -> Mapping[int, str]:
    """The trimmed output of each scenario step of ``failures`` that failed or couldn't start,
    by its scenario's id; a killed step gives none."""
    return {
        scenario_id: trim_output(found.reason)
        for found in failures
        if isinstance(found, StepFailure)
        and (scenario_id := parse_scenario_name(found.step.name)) is not None
    }


def read_scenario_steps(
    verdicts: Verdicts, unprepared: Collection[str]
) -> tuple[tuple[int, RunVerdict], ...]:
    """How each scenario step of ``verdicts`` came out, by its scenario's id, in order; one
    unstarted and named in ``unprepared`` came out unprepared."""
    return tuple(
        (scenario_id, _read_verdict(name, verdict, unprepared))
        for name, verdict in verdicts
        if (scenario_id := parse_scenario_name(name)) is not None
    )


def _read_verdict(name: str, verdict: StepVerdict, unprepared: Collection[str]) -> RunVerdict:
    return "unprepared" if verdict == "unstarted" and name in unprepared else verdict


def word_scenario_files_unread(step: str) -> str:
    return f"No scenario {step} to run is held."


def word_scenario_changed(step: str) -> str:
    return f"Scenario {step} changed since its run fired."
