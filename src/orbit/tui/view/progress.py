"""Notes on a task's run: what each reads as. The tab strip says which tab each goes under."""

from typing import assert_never

from orbit.protocol import (
    SkipReason,
    StepState,
    TaskMerged,
    TaskStarted,
    TaskState,
    VerificationFinished,
    VerificationResult,
    VerificationSkipped,
    VerificationStarted,
)
from orbit.tui.view.common import EntryKind
from orbit.tui.view.transcript import note_entry

SKIP_REASONS: dict[SkipReason, str] = {
    "tools_off": "tools were off",
    "no_changes": "no files changed",
    "unchanged": "unchanged since the last failed check",
    "no_steps": "no verification steps configured",
    "no_matching_steps": "no step checks the files changed",
}

TaskProgress = (
    TaskStarted | VerificationStarted | VerificationSkipped | VerificationFinished | TaskMerged
)
"""Events noted in the transcript as a task runs: its header, verification results and merge."""


def progress_entry(
    event: TaskProgress,
    state: TaskState | None,
    steps: tuple[StepState, ...],
) -> tuple[str, EntryKind]:
    """``event`` as a transcript entry.

    ``state`` is the event's task, None when it isn't on the list (removed meanwhile, or the
    startup check's). ``steps`` are the verification steps the event's step indexes.
    """
    if isinstance(event, TaskStarted):
        return task_started_entry(event.task_id, state)
    if isinstance(event, TaskMerged):
        return note_entry(event)
    return verification_entry(event, steps)


def verification_entry(
    event: VerificationStarted | VerificationSkipped | VerificationFinished,
    steps: tuple[StepState, ...],
) -> tuple[str, EntryKind]:
    """A verification step starting or finishing, or verification skipped, as a transcript
    entry; ``steps`` are the steps the event's step indexes."""
    match event:
        case VerificationStarted(step=step):
            return verification_started_entry(step_name(steps, step))
        case VerificationSkipped(reason=reason):
            return verification_skipped_entry(reason)
        case VerificationFinished(step=step, result=result):
            return verification_finished_entry(step_name(steps, step), result)
        case _:
            assert_never(event)


def step_name(steps: tuple[StepState, ...], step: int) -> str:
    """The name of step ``step`` of ``steps``, or its number when ``steps`` don't hold it, as
    when a session's log is replayed with other steps shown, or none."""
    if step < len(steps):
        return steps[step].name
    return f"step {step + 1}"


def task_started_entry(task_id: str, state: TaskState | None) -> tuple[str, EntryKind]:
    """A task's header: its ``task_id`` and prompt; a task that isn't on the list (``state``
    None) is headed by its id alone."""
    if state is None:
        return f"Task {task_id}", "user"
    return f"Task {task_id}: {state.task.prompt}", "user"


def verification_started_entry(name: str) -> tuple[str, EntryKind]:
    return f"🔍 Verifying: {name}…", "verify"


def verification_skipped_entry(reason: SkipReason) -> tuple[str, EntryKind]:
    return f"⏩ Verification skipped: {SKIP_REASONS[reason]}", "verify"


def verification_finished_entry(name: str, result: VerificationResult) -> tuple[str, EntryKind]:
    """Step ``name``'s ``result`` as an entry: reused, passed or failed; a reused step never
    reads as a fresh pass."""
    match result:
        case "reused":
            return f"🔁 Verification reused: {name}", "verify"
        case "passed":
            return f"✅ Verification passed: {name}", "verify"
        case "failed":
            return f"❌ Verification failed: {name}", "error"
        case _:
            assert_never(result)
