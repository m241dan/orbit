from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from functools import reduce
from typing import Final, Literal

from orbit.agent.domain.scenario_runs import (
    ScenarioVersion,
    count_unsent_run,
    is_same_state,
    record_or_count_version,
)
from orbit.agent.domain.scenarios import (
    SETTLED_STATUSES,
    LoadedScenario,
    Scenario,
    ScenarioRefused,
    ScenarioRunResult,
    ScenarioStop,
    ScenarioVerdict,
    StoredScenario,
    UnrecordedRunReason,
    answer_owner,
    count_unrecorded_run,
    edit_scenario,
    mark_stopped,
    retire_scenario,
)
from orbit.protocol import (
    CHANGED_RUN,
    UNCLEAR_VERDICT,
    UNSENT_RUN,
    HiddenTest,
    ScenarioApprover,
    ScenarioShown,
    ScenarioStepState,
)
from orbit.protocol.scenarios import (
    ANSWERED_STEP,
    APPROVED_STEP,
    ASKED_STEP,
    EDITED_STEP,
    JUDGED_STEP,
    PROPOSED_STEP,
    RAN_STEP,
    RETIRED_STEP,
    STOPPED_STEP,
    UNRECORDED_RESULT,
)
from orbit.wording import ELLIPSIS, keep_head

StepKind = Literal[
    "proposed",
    "edited",
    "approved",
    "written",
    "ran",
    "judged",
    "asked",
    "answered",
    "fix_queued",
    "rewrite_queued",
    "stopped",
    "retired",
]
QueuedStepKind = Literal["fix_queued", "rewrite_queued"]
RunResult = Literal["passed", "failed", "unrecorded"]

MAX_SCENARIO_STEPS: Final = 100
MAX_STEP_WORDS: Final = 2000


@dataclass(frozen=True)
class ScenarioStep:
    """A step of a scenario's history: its ``kind``, taken at ``at``, the task behind it,
    ``task_id``, if any, its ``words``, never a test's files, seed or output, how many runs in a
    row it stands for, ``count``, and, for a run, its ``result``."""

    at: datetime
    kind: StepKind
    task_id: str | None
    words: str | None
    count: int = 1
    result: RunResult | None = None


@dataclass(frozen=True)
class ChangedScenario(StoredScenario):
    """A scenario's state as a change leaves it, with the ``steps`` that change adds to its
    history, saved in the same write."""

    steps: tuple[ScenarioStep, ...] = ()


def build_step(
    at: datetime,
    kind: StepKind,
    task_id: str | None = None,
    words: str | None = None,
    result: RunResult | None = None,
) -> ScenarioStep:
    """The step of ``kind`` taken at ``at``, its ``words`` cut to :data:`MAX_STEP_WORDS`."""
    kept = None if words is None else keep_head(words, MAX_STEP_WORDS, ELLIPSIS)
    return ScenarioStep(at, kind, task_id, kept, result=result)


def build_proposed_step(scenario: Scenario) -> ScenarioStep:
    return build_step(scenario.at, PROPOSED_STEP, words=scenario.author)


def build_unrecorded_step(at: datetime, reason: UnrecordedRunReason) -> ScenarioStep:
    return build_step(at, RAN_STEP, words=reason, result=UNRECORDED_RESULT)


def list_taken_steps(stored: StoredScenario) -> tuple[ScenarioStep, ...]:
    """The steps ``stored``'s change adds to its history, none for a state alone."""
    return stored.steps if isinstance(stored, ChangedScenario) else ()


def drop_steps(stored: StoredScenario) -> StoredScenario:
    return StoredScenario(stored.id, stored.scenario)


def take_step[R](changed: StoredScenario | R, step: ScenarioStep) -> StoredScenario | R:
    """``changed`` with ``step`` added to the steps its change takes, when it's a scenario's
    state; anything else as it is."""
    if not isinstance(changed, StoredScenario):
        return changed
    return ChangedScenario(changed.id, changed.scenario, (*list_taken_steps(changed), step))


def take_step_if_changed[R](
    before: StoredScenario, changed: StoredScenario | R, step: ScenarioStep
) -> StoredScenario | R:
    """``changed`` with ``step`` taken, as :func:`take_step` takes it, when its state differs
    from ``before``'s."""
    if isinstance(changed, StoredScenario) and changed.scenario == before.scenario:
        return changed
    return take_step(changed, step)


def take_run_step(
    stored: StoredScenario, snapshot: ScenarioVersion, result: ScenarioRunResult, at: datetime
) -> StoredScenario:
    """``stored`` once its run, heard at ``at``, gave ``result``, with the ``ran`` step that
    takes: ``result`` recorded for the version ``snapshot`` took, or, for another version, the
    run counted as :data:`CHANGED_RUN`; a disputed or retired scenario stays as it was."""
    recorded = record_or_count_version(stored, snapshot, result, at)
    if not is_same_state(snapshot, stored):
        return take_step_if_changed(stored, recorded, build_unrecorded_step(at, CHANGED_RUN))
    if stored.scenario.status in SETTLED_STATUSES:
        return recorded
    return take_step(recorded, build_step(at, RAN_STEP, result=result))


def take_counted_run_step(
    stored: StoredScenario, reason: UnrecordedRunReason, at: datetime
) -> StoredScenario:
    """``stored`` once a run heard at ``at`` gave no result, for ``reason``, with the ``ran``
    step that takes; a retired scenario stays as it was."""
    counted = count_unrecorded_run(stored, reason, at)
    return take_step_if_changed(stored, counted, build_unrecorded_step(at, reason))


def take_unsent_step(stored: StoredScenario, at: datetime) -> StoredScenario:
    """``stored`` once a run fired for it at ``at`` was never sent to a set, with the ``ran``
    step that takes, as :func:`count_unsent_run` counts it."""
    counted = count_unsent_run(stored, at)
    return take_step_if_changed(stored, counted, build_unrecorded_step(at, UNSENT_RUN))


def take_judged_steps[R](
    changed: StoredScenario | R, verdict: ScenarioVerdict, at: datetime
) -> StoredScenario | R:
    """``changed`` with the ``judged`` step the arbiter's ``verdict``, acted on at ``at``, takes,
    its kind and words, and for an ``unclear`` one the ``asked`` step with its question."""
    judged = take_step(changed, build_step(at, JUDGED_STEP, words=word_verdict(verdict)))
    if verdict.kind != UNCLEAR_VERDICT:
        return judged
    return take_step(judged, build_step(at, ASKED_STEP, words=verdict.words))


def word_verdict(verdict: ScenarioVerdict) -> str:
    return f"{verdict.kind}: {verdict.words}"


def take_stopped_step(
    stored: StoredScenario, stop: ScenarioStop | None, at: datetime
) -> StoredScenario:
    """``stored`` with ``stop`` marked, as :func:`mark_stopped` marks it, and the ``stopped``
    step its reason takes at ``at`` when that newly stops it."""
    marked = mark_stopped(stored, stop)
    reason = marked.scenario.stopped
    if reason is None or reason == stored.scenario.stopped:
        return marked
    return take_step(marked, build_step(at, STOPPED_STEP, words=reason))


def take_edited_step(
    stored: StoredScenario, title: str, sentence: str, at: datetime
) -> StoredScenario | ScenarioRefused:
    """``stored`` edited to ``title`` and ``sentence``, as :func:`edit_scenario` edits it, with
    the ``edited`` step that takes at ``at``."""
    edited = edit_scenario(stored, title, sentence)
    return take_step_if_changed(stored, edited, build_step(at, EDITED_STEP))


def take_approved_step(
    stored: StoredScenario,
    approved: StoredScenario | ScenarioRefused,
    approved_by: ScenarioApprover,
    at: datetime,
) -> StoredScenario | ScenarioRefused:
    """``approved``, ``stored``'s approval by ``approved_by``, with the ``approved`` step naming
    its approver taken at ``at`` when that changes its state."""
    step = build_step(at, APPROVED_STEP, words=approved_by)
    return take_step_if_changed(stored, approved, step)


def take_retired_step(stored: StoredScenario, at: datetime) -> StoredScenario:
    """``stored`` retired, as :func:`retire_scenario` retires it, with the ``retired`` step that
    takes at ``at`` when it wasn't already."""
    return take_step_if_changed(stored, retire_scenario(stored), build_step(at, RETIRED_STEP))


def take_answered_step(
    stored: StoredScenario, answer: str, at: datetime
) -> StoredScenario | ScenarioRefused:
    """``stored`` once the owner gives ``answer``, as :func:`answer_owner` takes it, with the
    ``answered`` step carrying ``answer`` taken at ``at``."""
    step = build_step(at, ANSWERED_STEP, words=answer)
    return take_step_if_changed(stored, answer_owner(stored), step)


def is_repeated_run(last: ScenarioStep, step: ScenarioStep) -> bool:
    """Whether ``step`` is a run giving what the ``last`` step of its history gave: the same
    result and, for a run without one, the same reason."""
    return (
        step.kind == RAN_STEP
        and last.kind == RAN_STEP
        and (last.result, last.words) == (step.result, step.words)
    )


def fold_step(last: ScenarioStep, step: ScenarioStep) -> ScenarioStep:
    """``last`` standing for one more run, ``step``, at its time."""
    return replace(last, at=step.at, count=last.count + 1)


def add_steps(
    history: Sequence[ScenarioStep], steps: Sequence[ScenarioStep]
) -> tuple[ScenarioStep, ...]:
    """``history``, oldest first, with ``steps`` added in order, each run repeating the last
    step folded into it, keeping the newest :data:`MAX_SCENARIO_STEPS`."""
    return reduce(_add_step, steps, tuple(history))[-MAX_SCENARIO_STEPS:]


def show_scenario(
    stored: StoredScenario, history: Sequence[ScenarioStep], loaded: LoadedScenario | None
) -> ScenarioShown:
    """``stored`` as ``ShowScenario`` shows it: its interface, its ``history``, given oldest
    first, newest first, and the test ``loaded`` holds when it was read, never its seed."""
    return ScenarioShown(
        scenario_id=stored.id,
        interface=stored.scenario.interface,
        history=tuple(describe_step(step) for step in reversed(history)),
        test=None if loaded is None else describe_test(loaded),
    )


def describe_step(step: ScenarioStep) -> ScenarioStepState:
    return ScenarioStepState(
        at=step.at,
        kind=step.kind,
        task_id=step.task_id,
        words=step.words,
        count=step.count,
        result=step.result,
    )


def describe_test(loaded: LoadedScenario) -> HiddenTest:
    written = loaded.written
    return HiddenTest(
        files=dict(written.files), command=written.command, last_output=loaded.last_output
    )


def _add_step(kept: tuple[ScenarioStep, ...], step: ScenarioStep) -> tuple[ScenarioStep, ...]:
    last = kept[-1] if kept else None
    if last is not None and is_repeated_run(last, step):
        return (*kept[:-1], fold_step(last, step))
    return (*kept, step)
