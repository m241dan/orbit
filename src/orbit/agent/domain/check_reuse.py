"""The check window: an agent's tool calls since its last foreign call, with the check runs Orbit
made for it, from which verification may count the agent's final passes as its own."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal, assert_never

from orbit.agent.domain.tools import (
    COMPLETE_TASK,
    GET_TASK,
    ORBIT_TOOLS,
    REPORT_PROGRESS,
    RUN_CHECK,
)
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import Event, ToolCallStarted

HOST_ENVIRONMENT = "host"
"""The environment of a step run on the host, not in a habitat."""


@dataclass(frozen=True)
class OrbitToolNames:
    """The names a runtime's stream reports Orbit's tools by: ``run_check``, ``get_task``,
    ``report_progress`` and ``complete_task``, such as Claude's ``mcp__orbit__run_check``, and
    Orbit's own name for each of its ``tools`` by the name the stream reports it by."""

    run_check: str
    get_task: str
    report_progress: str
    complete_task: str
    tools: Mapping[str, str]


def name_orbit_tools(name: Callable[[str], str]) -> OrbitToolNames:
    """Orbit's tools as a runtime reports them, each by the ``name`` it gives Orbit's tool."""
    return OrbitToolNames(
        run_check=name(RUN_CHECK),
        get_task=name(GET_TASK),
        report_progress=name(REPORT_PROGRESS),
        complete_task=name(COMPLETE_TASK),
        tools={name(tool): tool for tool in ORBIT_TOOLS},
    )


def mark_orbit_tool(event: Event, names: OrbitToolNames) -> Event:
    """``event``, a tool call's start carrying Orbit's own name for the tool when the runtime's
    ``names`` say it's one of Orbit's; any other event as it is."""
    match event:
        case ToolCallStarted(name=name) if name in names.tools:
            return event.model_copy(update={"orbit_tool": names.tools[name]})
        case _:
            return event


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
    """A ``complete_task`` call with ``summary``, which neither clears the window nor counts as a
    run; ``None`` when it carries no string summary, as a call rejected for its arguments before
    it reaches Orbit does."""

    summary: str | None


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
class CheckTicket:
    """A ``run_check`` call of ``step`` as Orbit received it, the ``number``-th of that step in
    the run, counting from 0, which pairs it with the ``number``-th start of ``step`` the stream
    reports."""

    step: str
    number: int


@dataclass(frozen=True)
class CompletionTicket:
    """A ``complete_task`` call with ``summary`` as Orbit received it, the ``number``-th with that
    summary in the run, counting from 0, which pairs it with the ``number``-th ``complete_task``
    start with that summary the stream reports. A call rejected for its arguments never reaches
    Orbit, and carries no string summary, so its start pairs with no call Orbit received."""

    summary: str | None
    number: int


@dataclass(frozen=True)
class CheckEntry:
    """A ``run_check`` call in the window: its ``call_id``, its ``step``, the ``number``-th start
    of that step in the run, the ``position`` of its start in the stream, whether a foreign call
    was in flight when it ``started``, and its ``run``, none until its result is recorded."""

    call_id: str
    step: str
    number: int
    position: int
    started: ForeignState
    run: CheckRun | None = None


@dataclass(frozen=True)
class CheckWindow:
    """An agent's tool calls since its last foreign call: the stream ``position`` of the next
    call's start, the ids of the foreign calls ``in_flight``, and the check ``entries``, in the
    order they started. Over the whole run, it also counts the ``starts`` of each step's checks
    the stream reported, the ``calls`` Orbit received, and, by summary, the ``completions``, the
    ``complete_task`` starts the stream reported, and the ``claims``, the ``complete_task`` calls
    Orbit received, and keeps the ``owed`` tickets of calls
    retired before the stream reported their start and the ``held`` runs, by ticket, of calls
    whose run Orbit recorded before the stream reported their start.

    Owed tickets and held runs outlast foreign calls: the start of their call can still arrive,
    and only its own start, the one of its step and number, consumes them."""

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
"""The window of a run with no calls yet."""


@dataclass(frozen=True)
class Reuse:
    """What verification may count passes from: the agent's check ``window`` as it stood once its
    claim's ``complete_task`` start arrived, and the ``environment`` verification runs in."""

    window: CheckWindow
    environment: str


def classify_call(name: str, arguments: Mapping[str, object], names: OrbitToolNames) -> CallKind:
    """The kind of the call to the tool ``name`` with ``arguments``, by the runtime's ``names``
    for Orbit's tools; a name matching none of them is foreign."""
    if name == names.run_check:
        return CheckCall(name_check_step(arguments))
    if name in (names.get_task, names.report_progress):
        return SafeCall()
    if name == names.complete_task:
        return CompletionCall(name_summary(arguments))
    return ForeignCall()


def name_check_step(arguments: Mapping[str, object]) -> str:
    """The step a ``run_check`` call with ``arguments`` names, empty when it names none."""
    step = arguments.get("step")
    return step if isinstance(step, str) else ""


def name_summary(arguments: Mapping[str, object]) -> str | None:
    """The summary a ``complete_task`` call with ``arguments`` gives, ``None`` when it gives no
    string."""
    summary = arguments.get("summary")
    return summary if isinstance(summary, str) else None


def record_call_start(window: CheckWindow, call_id: str, kind: CallKind) -> CheckWindow:
    """The ``window`` after the call ``call_id`` of ``kind`` started: a foreign call clears the
    entries and joins those in flight, a check call adds a pending entry for its step unless its
    call was already retired, a completion call is counted by its summary, and every start
    advances the position."""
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
    """The ``advanced`` ``window`` after the check call ``call_id`` of ``step`` started: its start
    counted, and an entry added for it, with its run if Orbit already recorded one, or, when its
    call was retired, its ticket paid."""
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
    """The ``window`` with Orbit's receipt of a ``run_check`` call of ``step`` counted, and that
    call's ticket."""
    ticket = CheckTicket(step, window.calls.get(step, 0))
    return replace(window, calls={**window.calls, step: ticket.number + 1}), ticket


def admit_completion_call(
    window: CheckWindow, summary: str | None
) -> tuple[CheckWindow, CompletionTicket]:
    """The ``window`` with Orbit's receipt of a ``complete_task`` call with ``summary`` counted,
    and that call's ticket."""
    ticket = CompletionTicket(summary, window.claims.get(summary, 0))
    return replace(window, claims={**window.claims, summary: ticket.number + 1}), ticket


def is_completion_reported(window: CheckWindow, ticket: CompletionTicket) -> bool:
    """Whether the stream has reported the start of the ``complete_task`` call with ``ticket``."""
    return window.completions.get(ticket.summary, 0) > ticket.number


def record_call_finish(window: CheckWindow, call_id: str) -> CheckWindow:
    """The ``window`` after the call ``call_id`` finished, no longer in flight; a call not in
    flight leaves it as it was."""
    if call_id not in window.in_flight:
        return window
    return replace(window, in_flight=window.in_flight - {call_id})


def record_check_run(window: CheckWindow, ticket: CheckTicket, run: CheckRun) -> CheckWindow:
    """The ``window`` with ``run`` attached to the entry of the call with ``ticket``, or as it was
    when a foreign call cleared that entry; when the stream hasn't reported that call's start
    yet, the ``window`` holding ``run`` for ``ticket``, so its start adds its entry with the run."""
    if ticket.number >= window.starts.get(ticket.step, 0):
        return replace(window, held={**window.held, ticket: run})
    entries = tuple(
        replace(entry, run=run)
        if (entry.step, entry.number) == (ticket.step, ticket.number)
        else entry
        for entry in window.entries
    )
    return replace(window, entries=entries)


def retire_check_call(window: CheckWindow, ticket: CheckTicket) -> CheckWindow:
    """The ``window`` without the entry of the call with ``ticket``, a ``run_check`` that won't
    run its step, so no later run attaches to it; when the stream hasn't reported that call's
    start yet, the ``window`` owing ``ticket``, so its start adds no entry."""
    if ticket.number >= window.starts.get(ticket.step, 0):
        return replace(window, owed=window.owed | {ticket})
    return replace(
        window,
        entries=tuple(
            entry
            for entry in window.entries
            if (entry.step, entry.number) != (ticket.step, ticket.number)
        ),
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


@dataclass(frozen=True)
class ProcessIdentity:
    """A live process: its ``pid``, and the clock ticks since boot it started at, ``start_ticks``,
    which tell it from a later process given the same pid."""

    pid: int
    start_ticks: int


ProcessCheck = Literal["clear", "strays", "unknown"]
"""Whether the agent left a process running beyond those it had at its first ``get_task``:
``"clear"`` when it didn't, ``"strays"`` when it did, and ``"unknown"`` when it can't be told."""


def check_processes(
    baseline: frozenset[ProcessIdentity] | None, now: frozenset[ProcessIdentity] | None
) -> ProcessCheck:
    """Whether the agent's processes ``now`` hold any beyond its ``baseline``: unknown when
    either scan is ``None``, having failed."""
    if baseline is None or now is None:
        return "unknown"
    return "clear" if now <= baseline else "strays"
