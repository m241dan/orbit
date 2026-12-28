from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Final, Literal

from orbit.protocol import (
    APPROVED_SCENARIO,
    DISPUTED_SCENARIO,
    DRAFT_SCENARIO,
    FAILING_SCENARIO,
    PASSING_SCENARIO,
    PLANNER_SCENARIO_AUTHOR,
    RETIRED_SCENARIO,
    WAITING_SCENARIO,
    ScenarioChanged,
)

ScenarioApproval = Literal["draft", "approved"]
ScenarioStatus = Literal["waiting", "failing", "passing", "disputed", "retired"]
ScenarioRunResult = Literal["passed", "failed"]
ScenarioWriting = Literal["unwritten", "written"]

PLANNER_AUTHOR = PLANNER_SCENARIO_AUTHOR
NO_FILES = "Give the scenario at least one file."
NO_COMMAND = "Give the command that runs the scenario."
RUN_STATUSES: Mapping[ScenarioRunResult, ScenarioStatus] = {
    "passed": PASSING_SCENARIO,
    "failed": FAILING_SCENARIO,
}
SCENARIO_PREFIX = "S"
SETTLED_STATUSES: frozenset[ScenarioStatus] = frozenset({DISPUTED_SCENARIO, RETIRED_SCENARIO})
UNWRITTEN_SCENARIO: Final = "unwritten"
WRITTEN_SCENARIO: Final = "written"


@dataclass(frozen=True)
class Scenario:
    """The state of a hidden scenario of the session ``session_id``: its one-line ``title``,
    its Given/When/Then ``sentence``, the ``interface`` it drives and the tasks it ``needs``,
    written by ``author`` at ``at``; ``writing`` says whether its files and command are saved,
    which are kept apart, in :class:`ScenarioFiles`."""

    session_id: str
    title: str
    sentence: str
    interface: str
    needs: tuple[str, ...]
    author: str
    at: datetime
    approval: ScenarioApproval = DRAFT_SCENARIO
    status: ScenarioStatus = WAITING_SCENARIO
    fix_attempts: int = 0
    write_attempts: int = 0
    writing: ScenarioWriting = UNWRITTEN_SCENARIO


@dataclass(frozen=True)
class ScenarioFiles:
    """A scenario's ``files``, by their paths inside the hidden folder, and the ``command`` that
    runs them; they never leave the store but to run, so both stay out of its ``repr``."""

    files: Mapping[str, str] = field(repr=False)
    command: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True)
class StoredScenario:
    id: int
    scenario: Scenario


@dataclass(frozen=True)
class LoadedScenario:
    """The scenario ``stored`` with the files and command ``written`` for it, none if it has
    none yet."""

    stored: StoredScenario
    written: ScenarioFiles


@dataclass(frozen=True)
class ScenarioCommand:
    """The scenario ``stored`` with the ``command`` written for it, read without its files; the
    command stays out of the ``repr``."""

    stored: StoredScenario
    command: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True)
class ScenarioRefused:
    reason: str


def name_scenario(scenario_id: int) -> str:
    return f"{SCENARIO_PREFIX}{scenario_id}"


def parse_scenario_name(name: str) -> int | None:
    number = name.removeprefix(SCENARIO_PREFIX)
    if number == name or not number.isascii() or not number.isdigit():
        return None
    return int(number)


def describe_scenario(stored: StoredScenario) -> ScenarioChanged:
    scenario = stored.scenario
    return ScenarioChanged(
        scenario_id=stored.id,
        title=scenario.title,
        sentence=scenario.sentence,
        author=scenario.author,
        approval=scenario.approval,
        status=scenario.status,
        needs=scenario.needs,
    )


def is_retired(stored: StoredScenario) -> bool:
    return stored.scenario.status == RETIRED_SCENARIO


def approve_scenario(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
    if is_retired(stored):
        return _refuse_retired(stored)
    if stored.scenario.approval == APPROVED_SCENARIO:
        return ScenarioRefused(f"Scenario {name_scenario(stored.id)} is already approved.")
    return replace(stored, scenario=replace(stored.scenario, approval=APPROVED_SCENARIO))


def approve_draft(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
    if stored.scenario.approval == APPROVED_SCENARIO and not is_retired(stored):
        return stored
    return approve_scenario(stored)


def check_approval(
    scenarios: Sequence[StoredScenario], ids: Sequence[int]
) -> ScenarioRefused | None:
    held = {stored.id: stored for stored in scenarios}
    refusals = (_check_approvable(held.get(scenario_id), scenario_id) for scenario_id in ids)
    return next((refusal for refusal in refusals if refusal is not None), None)


def _check_approvable(stored: StoredScenario | None, scenario_id: int) -> ScenarioRefused | None:
    if stored is None:
        return ScenarioRefused(word_unknown_scenario(scenario_id))
    if is_retired(stored):
        return _refuse_retired(stored)
    return None


def refuse_scenario_save(files: Collection[str], command: Sequence[str]) -> str | None:
    """Why saving ``files`` to run with ``command`` is refused, or none: a scenario needs at
    least one file and a command whose first word isn't blank."""
    if not files:
        return NO_FILES
    return NO_COMMAND if not command or not command[0].strip() else None


def save_scenario_files(
    stored: StoredScenario, written: ScenarioFiles
) -> StoredScenario | ScenarioRefused:
    """The state of ``stored`` once ``written`` is saved for it, or why saving it is refused."""
    if is_retired(stored):
        return _refuse_retired(stored)
    refusal = refuse_scenario_save(written.files, written.command)
    if refusal is not None:
        return ScenarioRefused(refusal)
    saved = replace(
        stored.scenario,
        writing=WRITTEN_SCENARIO,
        status=WAITING_SCENARIO,
        write_attempts=stored.scenario.write_attempts + 1,
    )
    return replace(stored, scenario=saved)


def record_scenario_run(stored: StoredScenario, result: ScenarioRunResult) -> StoredScenario:
    if stored.scenario.status in SETTLED_STATUSES:
        return stored
    return replace(stored, scenario=replace(stored.scenario, status=RUN_STATUSES[result]))


def dispute_scenario(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
    if is_retired(stored):
        return _refuse_retired(stored)
    return replace(stored, scenario=replace(stored.scenario, status=DISPUTED_SCENARIO))


def retire_scenario(stored: StoredScenario) -> StoredScenario:
    return replace(stored, scenario=replace(stored.scenario, status=RETIRED_SCENARIO))


def edit_scenario(
    stored: StoredScenario, title: str, sentence: str
) -> StoredScenario | ScenarioRefused:
    if is_retired(stored):
        return _refuse_retired(stored)
    edited = replace(
        stored.scenario,
        title=title,
        sentence=sentence,
        approval=DRAFT_SCENARIO,
        status=WAITING_SCENARIO,
    )
    return replace(stored, scenario=edited)


def wait_scenario(stored: StoredScenario) -> StoredScenario:
    if is_retired(stored):
        return stored
    return replace(stored, scenario=replace(stored.scenario, status=WAITING_SCENARIO))


def count_scenario_fix(stored: StoredScenario) -> StoredScenario:
    counted = replace(stored.scenario, fix_attempts=stored.scenario.fix_attempts + 1)
    return replace(stored, scenario=counted)


def _refuse_retired(stored: StoredScenario) -> ScenarioRefused:
    return ScenarioRefused(f"Scenario {name_scenario(stored.id)} is retired.")


def word_unread_scenarios(reason: str) -> str:
    return f"The scenarios couldn't be read, so none are shown: {reason}"


def word_unknown_scenario(scenario_id: int) -> str:
    return f"No scenario {name_scenario(scenario_id)}."
