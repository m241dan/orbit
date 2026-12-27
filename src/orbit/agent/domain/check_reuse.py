from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any, Literal, assert_never

from orbit.agent.domain.stray_processes import (
    ProcessIdentity,
    ProcessScan,
    Unscanned,
    is_scanned,
    word_strays,
)
from orbit.agent.domain.tool_arguments import read_string
from orbit.agent.domain.tools import (
    COMPLETE_TASK,
    GET_TASK,
    REPORT_PROGRESS,
    RUN_CHECK,
)
from orbit.agent.domain.trees import GitFailed, NotTaken, Tree
from orbit.agent.domain.verification import VerificationStep
from orbit.wording import counted


@dataclass(frozen=True)
class ForeignCall:
    tool: str


@dataclass(frozen=True)
class CheckCall:
    step: str


@dataclass(frozen=True)
class SafeCall:
    pass


@dataclass(frozen=True)
class CompletionCall:
    summary: str | None


CallKind = ForeignCall | CheckCall | SafeCall | CompletionCall

CheckResult = Literal["passed", "failed"]

ForeignState = Literal["clear", "foreign_in_flight"]

EntryOrder = tuple[int, int]

RunScope = Literal["full", "narrowed"]


@dataclass(frozen=True)
class CheckRun:
    step: str
    command: tuple[str, ...]
    result: CheckResult
    tree_before: Tree
    tree_after: Tree
    environment: str
    scope: RunScope = "full"


@dataclass(frozen=True)
class CheckTicket:
    """The ``number``-th ``run_check`` call of ``step`` Orbit received, counting from 0, which
    pairs it with the ``number``-th start of ``step`` the stream reports."""

    step: str
    number: int


@dataclass(frozen=True)
class CompletionTicket:
    """The ``number``-th ``complete_task`` call with ``summary`` Orbit received, counting from
    0, which pairs it with the ``number``-th such start the stream reports."""

    summary: str | None
    number: int


@dataclass(frozen=True)
class CheckEntry:
    """The start of a ``run_check`` call at ``position``; a call that ran a pass of several steps
    has one entry per step it ran, numbered by ``part`` in the order they ran."""

    call_id: str
    step: str
    number: int
    position: int
    started: ForeignState
    run: CheckRun | None = None
    started_during: str | None = None
    part: int = 0


@dataclass(frozen=True)
class CheckWindow:
    """The ``in_flight_tools`` name each foreign call in flight by its id, earliest first;
    ``cleared_by`` is the latest foreign tool since one cleared check entries, until the next
    entry. The ``owed`` tickets and the runs ``held`` for each ticket outlast foreign calls, as
    only the start of their own call, of its step and number, consumes them."""

    position: int
    in_flight: frozenset[str]
    entries: tuple[CheckEntry, ...]
    starts: Mapping[str, int] = field(default_factory=dict)
    calls: Mapping[str, int] = field(default_factory=dict)
    owed: frozenset[CheckTicket] = frozenset()
    held: Mapping[CheckTicket, tuple[CheckRun, ...]] = field(default_factory=dict)
    completions: Mapping[str | None, int] = field(default_factory=dict)
    claims: Mapping[str | None, int] = field(default_factory=dict)
    in_flight_tools: Mapping[str, str] = field(default_factory=dict)
    cleared_by: str | None = None


EMPTY_WINDOW = CheckWindow(position=0, in_flight=frozenset(), entries=())


@dataclass(frozen=True)
class Reuse:
    window: CheckWindow
    environment: str


ReuseReason = Literal[
    "no_baseline",
    "completion_not_seen",
    "strays",
    "foreign_in_flight",
    "window_empty",
    "no_run",
    "run_failed",
    "command_changed",
    "environment_changed",
    "tree_changed",
    "out_of_order",
    "narrowed",
    "proofs",
]

SCAN_FAILED = "the process scan failed"

COMPLETION_WAIT = timedelta(seconds=5)

PROOFS_FRESH = "Every check runs fresh: this task carries proofs."


@dataclass(frozen=True)
class ReuseStop:
    reason: ReuseReason
    detail: str
    strays: int = 0


@dataclass(frozen=True)
class ReuseOutcome:
    """The ``reused`` of the ``picked`` steps, with the ``stop`` saying why no more were, which is
    ``None`` exactly when every picked step was reused."""

    reused: int
    picked: int
    stop: ReuseStop | None


def word_reuse(outcome: ReuseOutcome) -> str:
    if outcome.stop is not None and outcome.stop.reason == "proofs":
        return PROOFS_FRESH
    reused = f"Reused {outcome.reused} of {counted(outcome.picked, 'check')}"
    if outcome.stop is None:
        return f"{reused}."
    return f"{reused}: {_word_stop(outcome.stop)}"


def _word_stop(stop: ReuseStop) -> str:
    match stop.reason:
        case "no_baseline":
            return _word_no_baseline(stop.detail)
        case "completion_not_seen":
            seconds = round(COMPLETION_WAIT.total_seconds())
            return f"the complete_task call wasn't reported within {seconds} seconds"
        case _:
            return _STOP_WORDS[stop.reason].format(detail=stop.detail)


def _word_no_baseline(detail: str) -> str:
    if detail == SCAN_FAILED:
        return SCAN_FAILED
    if not detail:
        return "orbit couldn't note the turn's processes"
    return f"the turn opened with {detail}, before orbit noted its processes"


_STOP_WORDS: Mapping[ReuseReason, str] = {
    "strays": "processes were left running: {detail}",
    "foreign_in_flight": "{detail} was still running",
    "window_empty": "{detail} ran after the last check",
    "no_run": "{detail} wasn't run with run_check",
    "run_failed": "{detail} failed when last run",
    "command_changed": "{detail} ran a command other than the configured one",
    "environment_changed": "{detail} ran in another environment",
    "tree_changed": "the files changed since {detail} ran",
    "out_of_order": "{detail} ran before the step before it",
    "narrowed": "{detail} ran only what the changes affect",
    "proofs": PROOFS_FRESH,
}


def find_baseline_stop(baseline: ProcessScan | None, opened_with: str | None) -> ReuseStop | None:
    if baseline is not None and is_scanned(baseline):
        return None
    return ReuseStop("no_baseline", "" if opened_with is None else opened_with)


def decide_reuse(
    baseline: ProcessScan | None,
    strays: frozenset[ProcessIdentity] | Unscanned,
    opened_with: str | None,
    reuse: Reuse,
) -> Reuse | ReuseStop:
    baseline_stop = find_baseline_stop(baseline, opened_with)
    if baseline_stop is not None:
        return baseline_stop
    if not is_scanned(strays):
        return ReuseStop("no_baseline", SCAN_FAILED)
    if strays:
        return ReuseStop("strays", word_strays(strays), len(strays))
    return reuse


def stop_for_proofs(
    reuse: Reuse | ReuseStop | None,
    proofs: Sequence[VerificationStep],
    agreed: Mapping[str, str | None],
) -> Reuse | ReuseStop | None:
    """``reuse``, or a stop of reason ``proofs`` when the task carries the steps ``proofs`` or
    its appeals ``agreed`` changes to the spec folder, so none of its earlier passes counts; no
    reuse stays none."""
    if reuse is None or not (proofs or agreed):
        return reuse
    return ReuseStop("proofs", "")


def stop_reuse(stop: ReuseStop, picked: Sequence[VerificationStep]) -> ReuseOutcome:
    return ReuseOutcome(0, len(picked), stop)


def classify_call(
    orbit_tool: str | None,
    tool: str,
    arguments: Mapping[str, object],
    read_only_tools: Collection[str],
) -> CallKind:
    if orbit_tool is None and tool in read_only_tools:
        return SafeCall()
    if orbit_tool == RUN_CHECK:
        return CheckCall(read_check_step(arguments))
    if orbit_tool in (GET_TASK, REPORT_PROGRESS):
        return SafeCall()
    if orbit_tool == COMPLETE_TASK:
        return CompletionCall(read_summary(arguments))
    return ForeignCall(tool)


def read_check_step(arguments: Mapping[str, Any]) -> str:
    return read_string(arguments, "step") or ""


def is_pass_asked(arguments: Mapping[str, Any]) -> bool:
    return arguments.get("step") in (None, "")


def read_summary(arguments: Mapping[str, Any]) -> str | None:
    return read_string(arguments, "summary")


def record_call_start(window: CheckWindow, call_id: str, kind: CallKind) -> CheckWindow:
    advanced = replace(window, position=window.position + 1)
    match kind:
        case ForeignCall(tool=tool):
            return _start_foreign(window, advanced, call_id, tool)
        case CheckCall(step=step):
            return _start_check(window, advanced, call_id, step)
        case CompletionCall(summary=summary):
            count = window.completions.get(summary, 0) + 1
            return replace(advanced, completions={**window.completions, summary: count})
        case SafeCall():
            return advanced
        case _:
            assert_never(kind)


def _start_foreign(
    window: CheckWindow, advanced: CheckWindow, call_id: str, tool: str
) -> CheckWindow:
    clears = bool(window.entries) or window.cleared_by is not None
    return replace(
        advanced,
        in_flight=window.in_flight | {call_id},
        in_flight_tools={**window.in_flight_tools, call_id: tool},
        entries=(),
        cleared_by=tool if clears else None,
    )


def _find_earliest_tool(window: CheckWindow) -> str | None:
    return next(iter(window.in_flight_tools.values()), None)


def _start_check(
    window: CheckWindow, advanced: CheckWindow, call_id: str, step: str
) -> CheckWindow:
    ticket = CheckTicket(step, window.starts.get(step, 0))
    counted_starts = replace(advanced, starts={**window.starts, step: ticket.number + 1})
    if ticket in window.owed:
        return replace(counted_starts, owed=window.owed - {ticket})
    entry = _build_entry(window, call_id, ticket)
    runs = window.held.get(ticket)
    entries = (entry,) if runs is None else _split_entry(entry, runs)
    held = {key: held_runs for key, held_runs in window.held.items() if key != ticket}
    return replace(counted_starts, entries=(*window.entries, *entries), held=held, cleared_by=None)


def _build_entry(window: CheckWindow, call_id: str, ticket: CheckTicket) -> CheckEntry:
    return CheckEntry(
        call_id=call_id,
        step=ticket.step,
        number=ticket.number,
        position=window.position,
        started="foreign_in_flight" if window.in_flight else "clear",
        started_during=_find_earliest_tool(window) if window.in_flight else None,
    )


def _split_entry(entry: CheckEntry, runs: tuple[CheckRun, ...]) -> tuple[CheckEntry, ...]:
    return tuple(replace(entry, run=run, part=part) for part, run in enumerate(runs))


def admit_check_call(window: CheckWindow, step: str) -> tuple[CheckWindow, CheckTicket]:
    ticket = CheckTicket(step, window.calls.get(step, 0))
    return replace(window, calls={**window.calls, step: ticket.number + 1}), ticket


def admit_completion_call(
    window: CheckWindow, summary: str | None
) -> tuple[CheckWindow, CompletionTicket]:
    ticket = CompletionTicket(summary, window.claims.get(summary, 0))
    return replace(window, claims={**window.claims, summary: ticket.number + 1}), ticket


def is_completion_reported(window: CheckWindow, ticket: CompletionTicket) -> bool:
    return window.completions.get(ticket.summary, 0) > ticket.number


def _is_check_reported(window: CheckWindow, ticket: CheckTicket) -> bool:
    return window.starts.get(ticket.step, 0) > ticket.number


def _is_entry_of(entry: CheckEntry, ticket: CheckTicket) -> bool:
    return (entry.step, entry.number) == (ticket.step, ticket.number)


def record_call_finish(window: CheckWindow, call_id: str) -> CheckWindow:
    if call_id not in window.in_flight:
        return window
    return replace(
        window,
        in_flight=window.in_flight - {call_id},
        in_flight_tools={
            key: tool for key, tool in window.in_flight_tools.items() if key != call_id
        },
    )


def record_check_run(window: CheckWindow, ticket: CheckTicket, run: CheckRun) -> CheckWindow:
    return record_check_runs(window, ticket, (run,))


def record_check_runs(
    window: CheckWindow, ticket: CheckTicket, runs: tuple[CheckRun, ...]
) -> CheckWindow:
    """Fill the start of the ``run_check`` call with ``ticket`` with ``runs``, one entry per run
    in the order given, or hold them until the stream reports that start."""
    if not _is_check_reported(window, ticket):
        return replace(window, held={**window.held, ticket: runs})
    entries = tuple(
        part
        for entry in window.entries
        for part in (_split_entry(entry, runs) if _is_entry_of(entry, ticket) else (entry,))
    )
    return replace(window, entries=entries)


def retire_check_call(window: CheckWindow, ticket: CheckTicket) -> CheckWindow:
    if not _is_check_reported(window, ticket):
        return replace(window, owed=window.owed | {ticket})
    return replace(
        window,
        entries=tuple(entry for entry in window.entries if not _is_entry_of(entry, ticket)),
    )


@dataclass(frozen=True)
class _Conditions:
    tree_now: Tree
    environment: str


def count_reusable_steps(
    window: CheckWindow, picked: Sequence[VerificationStep], tree_now: Tree, environment: str
) -> ReuseOutcome:
    """The number of leading steps of ``picked``, which must be in the order verification runs them,
    may count as passed without running, and why no more may; none while a foreign call is in
    flight."""
    if not picked:
        return ReuseOutcome(0, 0, None)
    stop = _find_window_stop(window)
    if stop is not None:
        return stop_reuse(stop, picked)
    return _count_leading(window.entries, picked, _Conditions(tree_now, environment), None)


def _find_window_stop(window: CheckWindow) -> ReuseStop | None:
    if window.in_flight:
        return ReuseStop("foreign_in_flight", _find_earliest_tool(window) or "")
    if not window.entries and window.cleared_by is not None:
        return ReuseStop("window_empty", window.cleared_by)
    return None


def _count_leading(
    entries: tuple[CheckEntry, ...],
    picked: Sequence[VerificationStep],
    conditions: _Conditions,
    after: EntryOrder | None,
) -> ReuseOutcome:
    if not picked:
        return ReuseOutcome(0, 0, None)
    order = _find_reusable(entries, picked[0], conditions, after)
    if order is None:
        return stop_reuse(_find_step_stop(entries, picked[0], conditions, after), picked)
    rest = _count_leading(entries, picked[1:], conditions, order)
    return ReuseOutcome(rest.reused + 1, rest.picked + 1, rest.stop)


def _find_reusable(
    entries: tuple[CheckEntry, ...],
    step: VerificationStep,
    conditions: _Conditions,
    after: EntryOrder | None,
) -> EntryOrder | None:
    runs = _find_runs(entries, step.name)
    if any(run.result == "failed" for _, run in runs):
        return None
    return next(
        (
            _order_entry(entry)
            for entry, run in _find_full(runs)
            if _is_sound(run, step, conditions) and _is_in_order(entry, after)
        ),
        None,
    )


def _find_step_stop(
    entries: tuple[CheckEntry, ...],
    step: VerificationStep,
    conditions: _Conditions,
    after: EntryOrder | None,
) -> ReuseStop:
    runs = _find_runs(entries, step.name)
    if not runs:
        return ReuseStop("no_run", step.name)
    if any(run.result == "failed" for _, run in runs):
        return ReuseStop("run_failed", step.name)
    full = _find_full(runs)
    if not full:
        return ReuseStop("narrowed", step.name)
    entry, run = full[-1]
    unsound = _find_unsound(run, step, conditions)
    if unsound is not None:
        return ReuseStop(unsound, step.name)
    return _find_order_stop(entry, step, after)


def _find_order_stop(
    entry: CheckEntry, step: VerificationStep, after: EntryOrder | None
) -> ReuseStop:
    if after is None:
        return ReuseStop("foreign_in_flight", entry.started_during or "")
    return ReuseStop("out_of_order", step.name)


def _find_runs(entries: tuple[CheckEntry, ...], step: str) -> list[tuple[CheckEntry, CheckRun]]:
    return [
        (entry, entry.run) for entry in entries if entry.run is not None and entry.run.step == step
    ]


def _find_full(
    runs: list[tuple[CheckEntry, CheckRun]],
) -> list[tuple[CheckEntry, CheckRun]]:
    return [(entry, run) for entry, run in runs if run.scope == "full"]


def _is_sound(run: CheckRun, step: VerificationStep, conditions: _Conditions) -> bool:
    return run.result == "passed" and _find_unsound(run, step, conditions) is None


def _find_unsound(
    run: CheckRun, step: VerificationStep, conditions: _Conditions
) -> ReuseReason | None:
    if run.command != step.command:
        return "command_changed"
    if run.environment != conditions.environment:
        return "environment_changed"
    if not _is_same_tree(run, conditions.tree_now):
        return "tree_changed"
    return None


def _is_same_tree(run: CheckRun, tree_now: Tree) -> bool:
    match tree_now:
        case str():
            return run.tree_before == run.tree_after == tree_now
        case GitFailed() | NotTaken():
            return False
        case _:
            assert_never(tree_now)


def _order_entry(entry: CheckEntry) -> EntryOrder:
    return (entry.position, entry.part)


def _is_in_order(entry: CheckEntry, after: EntryOrder | None) -> bool:
    return entry.started == "clear" if after is None else _order_entry(entry) > after
