"""What the other view modules share: entry kinds, the spinner, status icons, model labels,
a wait for a coder and its wording, token counts, the lines of text, where a
list's highlight goes, the ids of a list's options, the keys a picker shows and the active
session."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from rich.cells import cell_len, set_cell_size

from orbit.protocol import (
    ACTIVE_STATUSES,
    UNSETTLED_STATUSES,
    Activity,
    ActivityKind,
    SessionSummary,
    Settings,
    StepStatus,
    TaskStatus,
)
from orbit.wording import counted, word_memory_wait

EntryKind = Literal[
    "user",
    "prompt",
    "assistant",
    "tool",
    "verify",
    "agent",
    "request",
    "error",
    "rule",
    "error_rule",
]
"""How a transcript entry is styled."""


# The arc spinner beside work in progress, and how fast it turns.
SPINNER_FRAMES = "◜◠◝◞◡◟"
SPINNER_FPS = 8

# Emoji drawn two cells wide on their own (no variation selector), so rows line up.
# Running tasks and steps show the spinner instead.
STATUS_ICONS: dict[TaskStatus, str] = {
    "pending": "⏳",
    "verifying": "🔍",
    "completed": "✅",
    "unverified": "❗",
    "cancelled": "🛑",
    "error": "❌",
    "gave_up": "🏳",
    "draft": "📝",
}
STEP_ICONS: dict[StepStatus, str] = {
    "pending": "⏳",
    "passed": "✅",
    "failed": "❌",
    "cancelled": "🛑",
    "skipped": "⏩",
    "reused": "♻️",
}


def spinner_frame(now: float) -> str:
    """The spinner frame at ``now`` seconds, padded to two columns like the emoji beside it."""
    return SPINNER_FRAMES[int(now * SPINNER_FPS) % len(SPINNER_FRAMES)] + " "


def ordinal(number: int) -> str:
    """``number`` as an ordinal: ``1st``, ``2nd``, ``3rd``, ``4th``, ``11th``, ``21st``."""
    suffixes = {1: "st", 2: "nd", 3: "rd"}
    teen = number % 100 in (11, 12, 13)
    suffix = "th" if teen else suffixes.get(number % 10, "th")
    return f"{number}{suffix}"


CODER_WAIT = "waiting for a coder"
"""A wait for a coder, in words, where nothing more is known about it."""


def coder_place(position: int | None) -> str | None:
    """Where a run at ``position`` in line for a coder is: ``next`` at 1, else the ordinal
    (``2nd``); none without a position."""
    if position is None:
        return None
    return "next" if position == 1 else ordinal(position)


def coder_wait_note(detail: str) -> str:
    """A short note that a run waits for a coder, with ``detail``: ``waiting: 2nd``."""
    return f"waiting: {detail}"


def coder_wait(activity: Sequence[Activity]) -> Activity | None:
    """The wait for a coder in ``activity``, if its task run waits for one."""
    return next((each for each in activity if each.kind == "waiting_for_coder"), None)


CHECKS_WAIT = "waiting for checks"
"""A wait for a check run's slot, in words, where nothing more is known about it."""


def find_check_waits(activity: Sequence[Activity]) -> tuple[Activity, ...]:
    """The waits for a check run's slot in ``activity``, one per task whose checks wait."""
    return tuple(each for each in activity if each.kind == "waiting_for_checks")


MEMORY_WAIT = "waiting for memory"
"""A wait for free memory, in words, where nothing more is known about it."""

WAIT_KINDS: frozenset[ActivityKind] = frozenset(
    {"waiting_for_coder", "waiting_for_checks", "waiting_for_memory"}
)
"""The kinds of activity that are waits rather than work."""


def find_memory_waits(activity: Sequence[Activity]) -> tuple[Activity, ...]:
    """The waits for free memory in ``activity``, one per run that waits."""
    return tuple(each for each in activity if each.kind == "waiting_for_memory")


def find_wait(activity: Sequence[Activity]) -> Activity | None:
    """The wait in ``activity``: its task run's for a coder, else the first of its tasks'
    checks' for a slot, else the first run's for free memory; none while none waits."""
    waits = (*find_check_waits(activity), *find_memory_waits(activity))
    return coder_wait(activity) or next(iter(waits), None)


def describe_wait(wait: Activity) -> str:
    """``wait``, for a coder or for checks, at its position in line, in words: ``waiting for a
    coder: 2nd in line``, ``waiting for checks: next in line`` at 1, and just ``waiting for
    checks`` without a position; for free memory, how much is free and how much is needed:
    ``waiting for memory: 1.2 GB free, needs 2 GB``."""
    if wait.kind == "waiting_for_memory":
        return _describe_memory_wait(wait)
    what = CODER_WAIT if wait.kind == "waiting_for_coder" else CHECKS_WAIT
    place = coder_place(wait.position)
    return what if place is None else f"{what}: {place} in line"


def _describe_memory_wait(wait: Activity) -> str:
    """``wait`` for free memory in words, with how much is free and needed if known."""
    free, needed = wait.free_bytes, wait.needed_bytes
    return MEMORY_WAIT if free is None or needed is None else word_memory_wait(free, needed)


WAITS_FOR_CODER: frozenset[TaskStatus] = UNSETTLED_STATUSES - ACTIVE_STATUSES
"""The statuses a task stands at while it waits for a coder: it hasn't started."""

WAITS_FOR_CHECKS: frozenset[TaskStatus] = ACTIVE_STATUSES
"""The statuses a task stands at while its checks wait for a slot: its work-lane agent's
``run_check`` as it runs, or its verification."""

WAITS_FOR_MEMORY = WAITS_FOR_CODER | WAITS_FOR_CHECKS
"""The statuses a task stands at while a run of it waits for free memory: its agent, before it
starts, or its checks."""


@dataclass(frozen=True)
class TaskWait:
    """The task ``task_id`` waiting, and what its row says of it, ``note``, while the task
    stands at one of ``statuses``, so a note that's out of date says nothing."""

    task_id: str
    note: str
    statuses: frozenset[TaskStatus] = WAITS_FOR_CODER


def find_wait_rows(activity: Sequence[Activity]) -> tuple[TaskWait, ...]:
    """The tasks waiting in ``activity`` and what their rows say: the task about to run, as
    :func:`coder_wait_row` says while it waits for a coder, then each task whose checks wait
    for a slot, on its own row: ``⏳ waiting for checks: 2nd in line``, then each task one of
    whose runs waits for free memory: ``⏳ waiting for memory: 1.2 GB free, needs 2 GB``; a wait
    whose task isn't known says nothing."""
    coder_row = coder_wait_row(activity)
    coder = () if coder_row is None else (TaskWait(*coder_row),)
    checks = tuple(
        TaskWait(wait.task_id, f"⏳ {describe_wait(wait)}", WAITS_FOR_CHECKS)
        for wait in find_check_waits(activity)
        if wait.task_id is not None
    )
    memory = tuple(
        TaskWait(wait.task_id, f"⏳ {describe_wait(wait)}", WAITS_FOR_MEMORY)
        for wait in find_memory_waits(activity)
        if wait.task_id is not None
    )
    return coder + checks + memory


def coder_wait_row(activity: Sequence[Activity]) -> tuple[str, str] | None:
    """The task about to run while ``activity``'s task run waits for a coder, and what its row
    says: ``⏳ waiting: 3 coders busy``, or ``⏳ waiting for a coder`` while how many are busy
    isn't known; none while it doesn't wait or its task isn't known."""
    wait = coder_wait(activity)
    task_id = next((each.task_id for each in activity if each.kind == "task_run"), None)
    if wait is None or task_id is None:
        return None
    return task_id, _wait_note(wait.busy)


def _wait_note(busy: int | None) -> str:
    """What the row of the task waiting for a coder says while ``busy`` coders hold the slots:
    ``⏳ waiting: 3 coders busy``, or ``⏳ waiting for a coder`` while that isn't known."""
    note = CODER_WAIT if busy is None else coder_wait_note(f"{counted(busy, 'coder')} busy")
    return f"⏳ {note}"


def model_label(settings: Settings) -> str:
    return settings.model or "default"


def clipped(text: str, limit: int) -> str:
    """``text``, or as much of it as fits ``limit`` cells with an ellipsis after it."""
    return text if cell_len(text) <= limit else f"{set_cell_size(text, limit - 1)}…"


TOKEN_UNITS = ((1_000_000, "M"), (1_000, "k"))
"""The units token counts are shown in, largest first."""


def token_text(count: int) -> str:
    """``count`` tokens, compact: as they are below a thousand, else in thousands (``k``) or
    millions (``M``), rounded down, with one decimal below 10 of the unit (``1.2M``, ``14k``)."""
    for unit, suffix in TOKEN_UNITS:
        if count >= unit:
            return _in_unit(count, unit) + suffix
    return str(count)


def _in_unit(count: int, unit: int) -> str:
    tenths = count * 10 // unit
    if tenths >= 100 or tenths % 10 == 0:
        return str(count // unit)
    return f"{tenths // 10}.{tenths % 10}"


def kept_highlight(
    shown_keys: Sequence[str | None], highlighted: int | None, keys: Sequence[str | None]
) -> int | None:
    """Where the highlight on row ``highlighted`` of rows with ``shown_keys`` goes once rows
    with ``keys`` are shown, a trailing action row's key being None: on the row with its key,
    or, when that's gone, on the row where it was, kept within the keyed rows, never moving
    onto the trailing action row; nowhere when nothing was highlighted, the trailing row it
    was on has gone or no keyed rows are left."""
    if highlighted is None or not keys:
        return None
    key = shown_keys[highlighted]
    if key in keys:
        return list(keys).index(key)
    return None if key is None else _nearest_keyed(highlighted, keys)


def _nearest_keyed(index: int, keys: Sequence[str | None]) -> int | None:
    """The keyed row of rows with ``keys`` nearest row ``index``, or None when there's none."""
    keyed = sum(1 for key in keys if key is not None)
    return min(index, keyed - 1) if keyed else None


ACTION_OPTION = "action"
"""The id of a list's trailing action row's option."""


def option_id(key: str | None) -> str:
    """The id of the option for the row with ``key``, a trailing action row's key being None."""
    return ACTION_OPTION if key is None else f"row {key}"


def picked_row(picked: str | None, keys: Sequence[str | None]) -> int | None:
    """Which of the rows with ``keys`` has the option with the id ``picked``; none once that
    row has gone."""
    ids = [option_id(key) for key in keys]
    return ids.index(picked) if picked in ids else None


@dataclass(frozen=True)
class ListHints:
    """The keys a picker's list shows: ``closing`` where escape closes it, and ``quitting`` at
    startup, where escape quits orbit."""

    closing: str
    quitting: str


def picker_hint(hints: ListHints, *, startup: bool, box: str | None) -> str:
    """The keys a picker shows: its text box's, ``box``, while that's shown, or else its list's
    ``hints``, where escape quits at ``startup``."""
    if box is not None:
        return box
    return hints.quitting if startup else hints.closing


def active_session(sessions: Sequence[SessionSummary]) -> SessionSummary | None:
    """The active session among ``sessions``; none if none is."""
    return next((summary for summary in sessions if summary.active), None)
