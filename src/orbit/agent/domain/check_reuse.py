"""The check window: an agent's tool calls since its last foreign call, with the check runs Orbit
made for it, from which verification may count the agent's final passes as its own."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal, assert_never

from orbit.agent.domain.tools import COMPLETE_TASK, GET_TASK, REPORT_PROGRESS, RUN_CHECK
from orbit.agent.domain.verification import VerificationStep

HOST_ENVIRONMENT = "host"
"""The environment of a step run on the host, not in a habitat."""


@dataclass(frozen=True)
class OrbitToolNames:
    """The names a runtime's stream reports Orbit's tools by: ``run_check``, ``get_task``,
    ``report_progress`` and ``complete_task``, such as Claude's ``mcp__orbit__run_check``."""

    run_check: str
    get_task: str
    report_progress: str
    complete_task: str


def name_orbit_tools(name: Callable[[str], str]) -> OrbitToolNames:
    """Orbit's tools as a runtime reports them, each by the ``name`` it gives Orbit's tool."""
    return OrbitToolNames(
        run_check=name(RUN_CHECK),
        get_task=name(GET_TASK),
        report_progress=name(REPORT_PROGRESS),
        complete_task=name(COMPLETE_TASK),
    )


@dataclass(frozen=True)
class ForeignCall:
    """A call that clears the window: any but Orbit's ``run_check``, ``get_task``,
    ``report_progress`` and ``complete_task``."""


@dataclass(frozen=True)
class CheckCall:
    """A ``run_check`` call, of the step named ``step``."""

    step: str


@dataclass(frozen=True)
class SafeCall:
    """A ``get_task`` or ``report_progress`` call, which leaves the window as it is."""


@dataclass(frozen=True)
class CompletionCall:
    """The ``complete_task`` call, which neither clears the window nor counts as a run."""


CallKind = ForeignCall | CheckCall | SafeCall | CompletionCall
"""What a tool call is to the window."""

CheckResult = Literal["passed", "failed"]
"""How a check run came out."""

ForeignState = Literal["clear", "foreign_in_flight"]
"""Whether a foreign call was in flight when a check started."""


@dataclass(frozen=True)
class CheckRun:
    """A run of the step named ``step``: its ``command``, its ``result``, the fingerprints of the
    tree before and after it, ``tree_before`` and ``tree_after`` (``None`` when the tree couldn't
    be fingerprinted), and the ``environment`` it ran in."""

    step: str
    command: tuple[str, ...]
    result: CheckResult
    tree_before: object
    tree_after: object
    environment: str


@dataclass(frozen=True)
class CheckEntry:
    """A ``run_check`` call in the window: its ``call_id``, its ``step``, the ``position`` of its
    start in the stream, whether a foreign call was in flight when it ``started``, and its
    ``run``, none until its result is recorded."""

    call_id: str
    step: str
    position: int
    started: ForeignState
    run: CheckRun | None = None


@dataclass(frozen=True)
class CheckWindow:
    """An agent's tool calls since its last foreign call: the stream ``position`` of the next
    call's start, the ids of the foreign calls ``in_flight``, and the check ``entries``, in the
    order they started."""

    position: int
    in_flight: frozenset[str]
    entries: tuple[CheckEntry, ...]


EMPTY_WINDOW = CheckWindow(position=0, in_flight=frozenset(), entries=())
"""The window of a run with no calls yet."""


def classify_call(name: str, arguments: Mapping[str, object], names: OrbitToolNames) -> CallKind:
    """The kind of the call to the tool ``name`` with ``arguments``, by the runtime's ``names``
    for Orbit's tools; a name matching none of them is foreign."""
    if name == names.run_check:
        return CheckCall(name_check_step(arguments))
    if name in (names.get_task, names.report_progress):
        return SafeCall()
    if name == names.complete_task:
        return CompletionCall()
    return ForeignCall()


def name_check_step(arguments: Mapping[str, object]) -> str:
    """The step a ``run_check`` call with ``arguments`` names, empty when it names none."""
    step = arguments.get("step")
    return step if isinstance(step, str) else ""


def record_call_start(window: CheckWindow, call_id: str, kind: CallKind) -> CheckWindow:
    """The ``window`` after the call ``call_id`` of ``kind`` started: a foreign call clears the
    entries and joins those in flight, a check call adds a pending entry for its step, and every
    start advances the position."""
    advanced = replace(window, position=window.position + 1)
    match kind:
        case ForeignCall():
            return replace(advanced, in_flight=window.in_flight | {call_id}, entries=())
        case CheckCall(step=step):
            entry = CheckEntry(
                call_id=call_id,
                step=step,
                position=window.position,
                started="foreign_in_flight" if window.in_flight else "clear",
            )
            return replace(advanced, entries=(*window.entries, entry))
        case SafeCall() | CompletionCall():
            return advanced
        case _:
            assert_never(kind)


def record_call_finish(window: CheckWindow, call_id: str) -> CheckWindow:
    """The ``window`` after the call ``call_id`` finished, no longer in flight; a call not in
    flight leaves it as it was."""
    if call_id not in window.in_flight:
        return window
    return replace(window, in_flight=window.in_flight - {call_id})


def record_check_run(window: CheckWindow, run: CheckRun) -> CheckWindow:
    """The ``window`` with ``run`` attached to the earliest entry of its step that has no run yet;
    with no such entry, the ``window`` as it was."""
    pending = _find_pending(window.entries, run.step)
    if pending is None:
        return window
    entries = tuple(
        replace(entry, run=run) if index == pending else entry
        for index, entry in enumerate(window.entries)
    )
    return replace(window, entries=entries)


def retire_check_call(window: CheckWindow, step: str) -> CheckWindow:
    """The ``window`` without the earliest entry of ``step`` that has no run yet, a ``run_check``
    that won't run it, so no later run attaches to it; with no such entry, the ``window`` as it
    was."""
    pending = _find_pending(window.entries, step)
    if pending is None:
        return window
    return replace(window, entries=window.entries[:pending] + window.entries[pending + 1 :])


def _find_pending(entries: tuple[CheckEntry, ...], step: str) -> int | None:
    """The index of the earliest of ``entries`` for ``step`` that has no run yet, if any."""
    return next(
        (index for index, entry in enumerate(entries) if entry.step == step and entry.run is None),
        None,
    )


@dataclass(frozen=True)
class _Conditions:
    """What a reusable run must match now: the fingerprint of the tree, ``tree_now``, and the
    ``environment`` verification runs in."""

    tree_now: object
    environment: str


def count_reusable_steps(
    window: CheckWindow, picked: Sequence[VerificationStep], tree_now: object, environment: str
) -> int:
    """How many leading steps of ``picked``, the steps verification would run in config order,
    may count as passed without running, from the runs in ``window`` on the tree ``tree_now`` in
    ``environment``; none while a foreign call is in flight."""
    if window.in_flight:
        return 0
    return _count_leading(window.entries, picked, _Conditions(tree_now, environment), None)


def _count_leading(
    entries: tuple[CheckEntry, ...],
    picked: Sequence[VerificationStep],
    conditions: _Conditions,
    after: int | None,
) -> int:
    """How many leading steps of ``picked`` have a reusable run in ``entries``, each started
    after the previous one's, the first after position ``after`` (``None`` for the first step of
    all)."""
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
    """The position of the earliest entry of ``step`` whose run may be reused, started after
    ``after`` (or, for the first step, with no foreign call in flight), if any; none when a run
    of ``step`` failed."""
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
    """The entries of ``step`` that have a run, each with its run, in the order they started."""
    return [(entry, entry.run) for entry in entries if entry.step == step and entry.run is not None]


def _is_sound(run: CheckRun, step: VerificationStep, conditions: _Conditions) -> bool:
    """Whether ``run`` passed with ``step``'s command in the ``conditions``' environment, leaving
    the tree as it is now."""
    return (
        run.result == "passed"
        and run.command == step.command
        and run.environment == conditions.environment
        and _is_same_tree(run, conditions.tree_now)
    )


def _is_same_tree(run: CheckRun, tree_now: object) -> bool:
    """Whether ``run``'s trees before and after are both ``tree_now``, all fingerprinted."""
    trees = (run.tree_before, run.tree_after, tree_now)
    return None not in trees and run.tree_before == run.tree_after == tree_now


def _is_in_order(entry: CheckEntry, after: int | None) -> bool:
    """Whether ``entry`` started after position ``after``, or, with no ``after``, with no foreign
    call in flight."""
    return entry.started == "clear" if after is None else entry.position > after
