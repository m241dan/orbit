from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal, assert_never

from orbit.agent.domain.tool_arguments import read_string
from orbit.agent.domain.tools import (
    COMPLETE_TASK,
    GET_TASK,
    REPORT_PROGRESS,
    RUN_CHECK,
)
from orbit.agent.domain.trees import GitFailed, NotTaken, Tree
from orbit.agent.domain.verification import VerificationStep


@dataclass(frozen=True)
class ForeignCall:
    pass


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


@dataclass(frozen=True)
class CheckRun:
    step: str
    command: tuple[str, ...]
    result: CheckResult
    tree_before: Tree
    tree_after: Tree
    environment: str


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
    call_id: str
    step: str
    number: int
    position: int
    started: ForeignState
    run: CheckRun | None = None


@dataclass(frozen=True)
class CheckWindow:
    """The ``owed`` tickets and ``held`` runs outlast foreign calls, as only the start of their
    own call, of its step and number, consumes them."""

    position: int
    in_flight: frozenset[str]
    entries: tuple[CheckEntry, ...]
    starts: Mapping[str, int] = field(default_factory=dict)
    calls: Mapping[str, int] = field(default_factory=dict)
    owed: frozenset[CheckTicket] = frozenset()
    held: Mapping[CheckTicket, CheckRun] = field(default_factory=dict)
    completions: Mapping[str | None, int] = field(default_factory=dict)
    claims: Mapping[str | None, int] = field(default_factory=dict)


EMPTY_WINDOW = CheckWindow(position=0, in_flight=frozenset(), entries=())


@dataclass(frozen=True)
class Reuse:
    window: CheckWindow
    environment: str


def classify_call(orbit_tool: str | None, arguments: Mapping[str, object]) -> CallKind:
    if orbit_tool == RUN_CHECK:
        return CheckCall(read_check_step(arguments))
    if orbit_tool in (GET_TASK, REPORT_PROGRESS):
        return SafeCall()
    if orbit_tool == COMPLETE_TASK:
        return CompletionCall(read_summary(arguments))
    return ForeignCall()


def read_check_step(arguments: Mapping[str, Any]) -> str:
    return read_string(arguments, "step") or ""


def read_summary(arguments: Mapping[str, Any]) -> str | None:
    return read_string(arguments, "summary")


def record_call_start(window: CheckWindow, call_id: str, kind: CallKind) -> CheckWindow:
    advanced = replace(window, position=window.position + 1)
    match kind:
        case ForeignCall():
            return replace(advanced, in_flight=window.in_flight | {call_id}, entries=())
        case CheckCall(step=step):
            return _start_check(window, advanced, call_id, step)
        case CompletionCall(summary=summary):
            count = window.completions.get(summary, 0) + 1
            return replace(advanced, completions={**window.completions, summary: count})
        case SafeCall():
            return advanced
        case _:
            assert_never(kind)


def _start_check(
    window: CheckWindow, advanced: CheckWindow, call_id: str, step: str
) -> CheckWindow:
    ticket = CheckTicket(step, window.starts.get(step, 0))
    counted = replace(advanced, starts={**window.starts, step: ticket.number + 1})
    if ticket in window.owed:
        return replace(counted, owed=window.owed - {ticket})
    entry = CheckEntry(
        call_id=call_id,
        step=step,
        number=ticket.number,
        position=window.position,
        started="foreign_in_flight" if window.in_flight else "clear",
        run=window.held.get(ticket),
    )
    held = {key: run for key, run in window.held.items() if key != ticket}
    return replace(counted, entries=(*window.entries, entry), held=held)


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
    return replace(window, in_flight=window.in_flight - {call_id})


def record_check_run(window: CheckWindow, ticket: CheckTicket, run: CheckRun) -> CheckWindow:
    if not _is_check_reported(window, ticket):
        return replace(window, held={**window.held, ticket: run})
    entries = tuple(
        replace(entry, run=run) if _is_entry_of(entry, ticket) else entry
        for entry in window.entries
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
) -> int:
    """The number of leading steps of ``picked``, which must be in the order verification runs
    them, that may count as passed without running; none while a foreign call is in flight."""
    if window.in_flight:
        return 0
    return _count_leading(window.entries, picked, _Conditions(tree_now, environment), None)


def _count_leading(
    entries: tuple[CheckEntry, ...],
    picked: Sequence[VerificationStep],
    conditions: _Conditions,
    after: int | None,
) -> int:
    if not picked:
        return 0
    position = _find_reusable(entries, picked[0], conditions, after)
    if position is None:
        return 0
    return 1 + _count_leading(entries, picked[1:], conditions, position)


def _find_reusable(
    entries: tuple[CheckEntry, ...],
    step: VerificationStep,
    conditions: _Conditions,
    after: int | None,
) -> int | None:
    runs = _find_runs(entries, step.name)
    if any(run.result == "failed" for _, run in runs):
        return None
    return next(
        (
            entry.position
            for entry, run in runs
            if _is_sound(run, step, conditions) and _is_in_order(entry, after)
        ),
        None,
    )


def _find_runs(entries: tuple[CheckEntry, ...], step: str) -> list[tuple[CheckEntry, CheckRun]]:
    return [(entry, entry.run) for entry in entries if entry.step == step and entry.run is not None]


def _is_sound(run: CheckRun, step: VerificationStep, conditions: _Conditions) -> bool:
    return (
        run.result == "passed"
        and run.command == step.command
        and run.environment == conditions.environment
        and _is_same_tree(run, conditions.tree_now)
    )


def _is_same_tree(run: CheckRun, tree_now: Tree) -> bool:
    match tree_now:
        case str():
            return run.tree_before == run.tree_after == tree_now
        case GitFailed() | NotTaken():
            return False
        case _:
            assert_never(tree_now)


def _is_in_order(entry: CheckEntry, after: int | None) -> bool:
    return entry.started == "clear" if after is None else entry.position > after
