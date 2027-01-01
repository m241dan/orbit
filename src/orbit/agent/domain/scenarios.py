from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Final, Literal

from orbit.protocol import (
    APPROVED_SCENARIO,
    DISPUTED_SCENARIO,
    DRAFT_SCENARIO,
    FAILING_SCENARIO,
    OWNER_APPROVAL,
    PASSING_SCENARIO,
    RETIRED_SCENARIO,
    STANDING_APPROVAL,
    WAITING_SCENARIO,
    ScenarioApprover,
    ScenarioChanged,
    ScenarioVerdictState,
    UnrecordedRunsState,
)
from orbit.protocol.scenarios import name_scenario

ScenarioApproval = Literal["draft", "approved"]
ScenarioStatus = Literal["waiting", "failing", "passing", "disputed", "retired"]
ArbiterVerdict = Literal["code", "scenario", "unclear"]
ScenarioRunResult = Literal["passed", "failed"]
ScenarioWriting = Literal["unwritten", "written"]
ScenarioListing = Literal["unlisted", "on_time", "late", "listed"]
StopScope = Literal["failing", "live"]
UnrecordedRunReason = Literal[
    "unconfirmed", "changed", "unsaved", "killed", "unprepared", "unstarted", "unsent"
]

NO_FILES = "Give the scenario at least one file."
NO_COMMAND = "Give the command that runs the scenario."
RUN_STATUSES: Mapping[ScenarioRunResult, ScenarioStatus] = {
    "passed": PASSING_SCENARIO,
    "failed": FAILING_SCENARIO,
}
SETTLED_STATUSES: frozenset[ScenarioStatus] = frozenset({DISPUTED_SCENARIO, RETIRED_SCENARIO})
UNWRITTEN_SCENARIO: Final = "unwritten"
WRITTEN_SCENARIO: Final = "written"
UNLISTED_SCENARIO: Final = "unlisted"
ON_TIME_SCENARIO: Final = "on_time"
LATE_SCENARIO: Final = "late"
LISTED_SCENARIO: Final = "listed"
MAX_WRITE_ATTEMPTS: Final = 3


@dataclass(frozen=True)
class ScenarioVerdict:
    """The arbiter's verdict ``kind`` on a scenario, in its ``words``, checked not to repeat the
    scenario's files or output."""

    kind: ArbiterVerdict
    words: str


@dataclass(frozen=True)
class UnrecordedRuns:
    """How many of a scenario's runs in a row gave no result, ``count``, the time the first of
    them was heard, ``since``, and why the last one gave none, ``reason``."""

    count: int
    since: datetime
    reason: UnrecordedRunReason


@dataclass(frozen=True)
class Scenario:
    """The state of a hidden scenario of the session ``session_id``: its one-line ``title``,
    its Given/When/Then ``sentence``, the ``interface`` it drives and the tasks it ``needs``,
    written by ``author`` at ``at``; ``writing`` says whether its files and command are saved,
    which are kept apart, in :class:`ScenarioFiles`, ``listing`` whether a writer's task has
    ever listed it, kept when that task is removed, or, as it was approved, it was found late
    and waits for a writer's task of its own or on time for its phase's writer, unlisted until
    then, ``question`` is the arbiter's question waiting for the owner's answer, if one is,
    ``unrecorded`` counts its runs in a row that gave no result, none since its last result,
    rewrite or edit, and ``without`` says what goes wrong if its behaviour doesn't hold and
    ``adds`` the rule it adds to the owner's design, each as its proposer gave it, none for one
    proposed before they were kept or, for ``adds``, when it adds none; ``verdict`` is the
    arbiter's latest verdict acted on and ``stopped`` why Orbit stopped working on it, both
    none since it last passed or was edited, and ``stopped`` also since a task for it was last
    queued; ``approved_by`` says who approved it, the owner or standing permission, none while
    it's a draft or for one approved before this was kept."""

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
    question: str | None = None
    listing: ScenarioListing = UNLISTED_SCENARIO
    unrecorded: UnrecordedRuns | None = None
    without: str | None = None
    adds: str | None = None
    verdict: ScenarioVerdict | None = None
    stopped: str | None = None
    approved_by: ScenarioApprover | None = None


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
    none yet, and the trimmed output of its last failed or unstarted step, ``last_output``,
    with the seed that step was given, ``last_seed``, both none once it passes; the output
    stays out of the ``repr``."""

    stored: StoredScenario
    written: ScenarioFiles
    last_output: str | None = field(default=None, repr=False)
    last_seed: int | None = None


@dataclass(frozen=True)
class LastRun:
    """The trimmed ``output`` of a scenario's step that failed or couldn't start, kept out of
    the ``repr``, and the ``seed`` that step was given."""

    output: str = field(repr=False)
    seed: int


@dataclass(frozen=True)
class ScenarioCommand:
    """The scenario ``stored`` with the ``command`` written for it, read without its files; the
    command stays out of the ``repr``."""

    stored: StoredScenario
    command: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True)
class ScenarioStop:
    """Why Orbit stopped working on a scenario, ``reason``, and the states it applies to,
    ``scope``: ``failing`` while the scenario is approved and failing, as judging's caps and
    missing roles are, ``live`` while it isn't retired, as the repairs' cap is."""

    reason: str
    scope: StopScope


@dataclass(frozen=True)
class ScenarioRefused:
    reason: str


def describe_scenario(
    stored: StoredScenario, blocked_by: str | None, fix_limit: int
) -> ScenarioChanged:
    """``stored`` as frontends see it, with the need found to have ended without landing,
    ``blocked_by``, if one was, and the fixes it may take, ``fix_limit``."""
    scenario = stored.scenario
    return ScenarioChanged(
        scenario_id=stored.id,
        title=scenario.title,
        sentence=scenario.sentence,
        author=scenario.author,
        approval=scenario.approval,
        status=scenario.status,
        needs=scenario.needs,
        question=scenario.question,
        written=scenario.writing == WRITTEN_SCENARIO,
        unrecorded=_describe_unrecorded(scenario.unrecorded),
        blocked_by=blocked_by,
        without=scenario.without,
        adds=scenario.adds,
        verdict=_describe_verdict(scenario.verdict),
        stopped=scenario.stopped,
        fix_attempts=scenario.fix_attempts,
        fix_limit=fix_limit,
        write_attempts=scenario.write_attempts,
        write_limit=MAX_WRITE_ATTEMPTS,
        approved_by=scenario.approved_by,
    )


def _describe_verdict(verdict: ScenarioVerdict | None) -> ScenarioVerdictState | None:
    if verdict is None:
        return None
    return ScenarioVerdictState(kind=verdict.kind, words=verdict.words)


def _describe_unrecorded(unrecorded: UnrecordedRuns | None) -> UnrecordedRunsState | None:
    if unrecorded is None:
        return None
    return UnrecordedRunsState(
        count=unrecorded.count, since=unrecorded.since, reason=unrecorded.reason
    )


def is_retired(stored: StoredScenario) -> bool:
    return stored.scenario.status == RETIRED_SCENARIO


def name_approver(standing: bool) -> ScenarioApprover:
    return STANDING_APPROVAL if standing else OWNER_APPROVAL


def approve_scenario(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
    return approve_as(stored, OWNER_APPROVAL)


def approve_as(
    stored: StoredScenario, approved_by: ScenarioApprover
) -> StoredScenario | ScenarioRefused:
    if is_retired(stored):
        return refuse_retired(stored)
    if stored.scenario.approval == APPROVED_SCENARIO:
        return ScenarioRefused(f"Scenario {name_scenario(stored.id)} is already approved.")
    approved = replace(stored.scenario, approval=APPROVED_SCENARIO, approved_by=approved_by)
    return replace(stored, scenario=approved)


def approve_draft(
    stored: StoredScenario, approved_by: ScenarioApprover
) -> StoredScenario | ScenarioRefused:
    if stored.scenario.approval == APPROVED_SCENARIO and not is_retired(stored):
        return stored
    return approve_as(stored, approved_by)


def check_approval(
    scenarios: Sequence[StoredScenario], ids: Sequence[int]
) -> ScenarioRefused | None:
    return _check_live(scenarios, ids)


def check_retirement(
    scenarios: Sequence[StoredScenario], ids: Sequence[int]
) -> ScenarioRefused | None:
    return _check_live(scenarios, ids)


def _check_live(scenarios: Sequence[StoredScenario], ids: Sequence[int]) -> ScenarioRefused | None:
    held = {stored.id: stored for stored in scenarios}
    refusals = (_check_held_live(held.get(scenario_id), scenario_id) for scenario_id in ids)
    return next((refusal for refusal in refusals if refusal is not None), None)


def _check_held_live(stored: StoredScenario | None, scenario_id: int) -> ScenarioRefused | None:
    if stored is None:
        return ScenarioRefused(word_unknown_scenario(scenario_id))
    if is_retired(stored):
        return refuse_retired(stored)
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
        return refuse_retired(stored)
    refusal = refuse_scenario_save(written.files, written.command)
    if refusal is not None:
        return ScenarioRefused(refusal)
    saved = replace(
        stored.scenario,
        writing=WRITTEN_SCENARIO,
        status=WAITING_SCENARIO,
        write_attempts=stored.scenario.write_attempts + 1,
        question=None,
        unrecorded=None,
    )
    return replace(stored, scenario=saved)


def record_scenario_run(stored: StoredScenario, result: ScenarioRunResult) -> StoredScenario:
    """``stored`` with ``result`` recorded, a pass dropping its verdict and why Orbit stopped
    on it; a disputed or retired scenario stays as it was."""
    if stored.scenario.status in SETTLED_STATUSES:
        return stored
    recorded = replace(stored.scenario, status=RUN_STATUSES[result], unrecorded=None)
    passed = replace(recorded, verdict=None, stopped=None) if result == "passed" else recorded
    return replace(stored, scenario=passed)


def count_unrecorded_run(
    stored: StoredScenario, reason: UnrecordedRunReason, at: datetime
) -> StoredScenario:
    """``stored`` once a run of it heard at ``at`` gave no result, for ``reason``: one more in its
    streak, which keeps the time of its first; a retired scenario stays as it was."""
    if is_retired(stored):
        return stored
    held = stored.scenario.unrecorded
    counted = (
        UnrecordedRuns(1, at, reason)
        if held is None
        else UnrecordedRuns(held.count + 1, held.since, reason)
    )
    return replace(stored, scenario=replace(stored.scenario, unrecorded=counted))


def dispute_scenario(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
    if is_retired(stored):
        return refuse_retired(stored)
    return replace(stored, scenario=replace(stored.scenario, status=DISPUTED_SCENARIO))


def ask_owner(stored: StoredScenario, question: str) -> StoredScenario | ScenarioRefused:
    """``stored`` disputed while ``question`` waits for the owner's answer, refused once it's
    retired."""
    if is_retired(stored):
        return refuse_retired(stored)
    asked = replace(stored.scenario, status=DISPUTED_SCENARIO, question=question)
    return replace(stored, scenario=asked)


def read_question(stored: StoredScenario) -> str | ScenarioRefused:
    """The question ``stored`` waits on the owner's answer to, refused once it's retired or when
    it has none waiting."""
    if is_retired(stored):
        return refuse_retired(stored)
    question = stored.scenario.question
    return ScenarioRefused(word_no_question(stored.id)) if question is None else question


def answer_owner(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
    """``stored`` failing again once the owner answers its question, with nothing stopped since
    the answer queues work on it, refused as :func:`read_question` refuses."""
    question = read_question(stored)
    if isinstance(question, ScenarioRefused):
        return question
    answered = replace(stored.scenario, status=FAILING_SCENARIO, question=None, stopped=None)
    return replace(stored, scenario=answered)


def retire_scenario(stored: StoredScenario) -> StoredScenario:
    retired = replace(stored.scenario, status=RETIRED_SCENARIO, question=None)
    return replace(stored, scenario=retired)


def edit_scenario(
    stored: StoredScenario, title: str, sentence: str
) -> StoredScenario | ScenarioRefused:
    if is_retired(stored):
        return refuse_retired(stored)
    edited = replace(
        stored.scenario,
        title=title,
        sentence=sentence,
        approval=DRAFT_SCENARIO,
        status=WAITING_SCENARIO,
        question=None,
        unrecorded=None,
        verdict=None,
        stopped=None,
        approved_by=None,
    )
    return replace(stored, scenario=edited)


def wait_scenario(stored: StoredScenario) -> StoredScenario:
    if is_retired(stored):
        return stored
    return replace(stored, scenario=replace(stored.scenario, status=WAITING_SCENARIO))


def mark_listed(stored: StoredScenario) -> StoredScenario:
    return replace(stored, scenario=replace(stored.scenario, listing=LISTED_SCENARIO))


def count_scenario_fix(stored: StoredScenario) -> StoredScenario:
    counted = replace(stored.scenario, fix_attempts=stored.scenario.fix_attempts + 1)
    return replace(stored, scenario=counted)


def keep_verdict(stored: StoredScenario, verdict: ScenarioVerdict) -> StoredScenario:
    return replace(stored, scenario=replace(stored.scenario, verdict=verdict))


def mark_stopped(stored: StoredScenario, stop: ScenarioStop | None) -> StoredScenario:
    """``stored`` with ``stop``'s reason as why Orbit stopped working on it, none clearing it;
    a retired scenario, or one out of ``stop``'s scope, stays as it was."""
    if is_retired(stored) or (stop is not None and not _is_in_scope(stored, stop.scope)):
        return stored
    stopped = None if stop is None else stop.reason
    return replace(stored, scenario=replace(stored.scenario, stopped=stopped))


def _is_in_scope(stored: StoredScenario, scope: StopScope) -> bool:
    return scope == "live" or is_approved_failing(stored)


def is_approved_failing(stored: StoredScenario) -> bool:
    scenario = stored.scenario
    return scenario.approval == APPROVED_SCENARIO and scenario.status == FAILING_SCENARIO


def refuse_retired(stored: StoredScenario) -> ScenarioRefused:
    return ScenarioRefused(f"Scenario {name_scenario(stored.id)} is retired.")


def word_unread_scenarios(reason: str) -> str:
    return f"The scenarios couldn't be read, so none are shown: {reason}"


def word_unknown_scenario(scenario_id: int) -> str:
    return f"No scenario {name_scenario(scenario_id)}."


def word_no_question(scenario_id: int) -> str:
    return f"Scenario {name_scenario(scenario_id)} has no question waiting."
