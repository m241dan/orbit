"""The check window: an agent's tool calls since its last foreign call, with the check runs Orbit
made for it, from which verification may count the agent's final passes as its own."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal, assert_never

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
        step = arguments.get("step")
        return CheckCall(step if isinstance(step, str) else "")
    if name in (names.get_task, names.report_progress):
        return SafeCall()
    if name == names.complete_task:
        return CompletionCall()
    return ForeignCall()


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


def _find_pending(entries: tuple[CheckEntry, ...], step: str) -> int | None:
    """The index of the earliest of ``entries`` for ``step`` that has no run yet, if any."""
    return next(
        (index for index, entry in enumerate(entries) if entry.step == step and entry.run is None),
        None,
    )
