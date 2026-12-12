from orbit.protocol import (
    StepState,
    TaskMerged,
    TaskSpec,
    TaskStarted,
    TaskState,
    VerificationFinished,
    VerificationSkipped,
    VerificationStarted,
)
from orbit.tui.view.progress import (
    progress_entry,
    task_started_entry,
    verification_finished_entry,
    verification_skipped_entry,
    verification_started_entry,
)

CODER_TASK = TaskState(id="7", task=TaskSpec(prompt="do it"))
STEPS = (StepState(name="Lint"), StepState(name="Tests"))


def test_a_started_task_is_headed_by_its_id() -> None:
    forty = TaskState(id="40", task=TaskSpec(prompt="do it"))
    note = progress_entry(TaskStarted(task_id="40"), forty, STEPS)
    assert note == ("Task 40: do it", "user")


def test_a_task_off_the_list_is_headed_by_its_id() -> None:
    assert progress_entry(TaskStarted(task_id="99"), None, STEPS) == ("Task 99", "user")


def test_verification_notes_name_the_step_they_index() -> None:
    started = VerificationStarted(task_id="7", step=1)
    assert progress_entry(started, CODER_TASK, STEPS) == ("🔍 Verifying: Tests…", "verify")
    failed = VerificationFinished(task_id="7", step=0, result="failed")
    assert progress_entry(failed, CODER_TASK, STEPS) == (
        "❌ Verification failed: Lint",
        "error",
    )


def test_verification_notes_of_steps_not_shown_name_them_by_number() -> None:
    # A viewed session's log, or one from before the steps changed, indexes steps not shown.
    started = VerificationStarted(task_id="7", step=0)
    assert progress_entry(started, CODER_TASK, ()) == ("🔍 Verifying: step 1…", "verify")
    passed = VerificationFinished(task_id="7", step=2, result="passed")
    assert progress_entry(passed, CODER_TASK, STEPS) == (
        "✅ Verification passed: step 3",
        "verify",
    )


def test_a_reused_step_is_noted_reused_not_passed() -> None:
    reused = VerificationFinished(task_id="7", step=1, result="reused")
    assert progress_entry(reused, CODER_TASK, STEPS) == (
        "🔁 Verification reused: Tests",
        "verify",
    )


def test_a_skipped_verification_says_why() -> None:
    skipped = VerificationSkipped(task_id="7", reason="no_changes")
    assert progress_entry(skipped, None, ()) == (
        "⏩ Verification skipped: no files changed",
        "verify",
    )


def test_a_merge_is_noted() -> None:
    merged = TaskMerged(task_id="7", result="merged")
    assert progress_entry(merged, CODER_TASK, STEPS) == (
        "⇢ Merged into the base branch.",
        "verify",
    )


def test_task_progress_entries() -> None:
    state = TaskState(id="7", task=TaskSpec(prompt="do it"))
    assert task_started_entry("7", state) == ("Task 7: do it", "user")
    # A task that isn't on the list has no prompt to show, only its id.
    assert task_started_entry("9", None) == ("Task 9", "user")
    assert verification_started_entry("Lint") == ("🔍 Verifying: Lint…", "verify")
    assert verification_skipped_entry("no_changes") == (
        "⏩ Verification skipped: no files changed",
        "verify",
    )
    assert verification_finished_entry("Lint", "passed") == (
        "✅ Verification passed: Lint",
        "verify",
    )
    assert verification_finished_entry("Lint", "failed") == (
        "❌ Verification failed: Lint",
        "error",
    )
    assert verification_finished_entry("Lint", "reused") == (
        "🔁 Verification reused: Lint",
        "verify",
    )


def test_no_steps_skip_reason_reads_naturally() -> None:
    text, kind = verification_skipped_entry("no_steps")
    assert text == "⏩ Verification skipped: no verification steps configured"
    assert kind == "verify"


def test_no_matching_steps_skip_reason_says_no_step_checks_the_files_changed() -> None:
    text, kind = verification_skipped_entry("no_matching_steps")
    assert text == "⏩ Verification skipped: no step checks the files changed"
    assert kind == "verify"


def test_unchanged_skip_reason_reads_naturally() -> None:
    text, kind = verification_skipped_entry("unchanged")
    assert "unchanged" in text and kind == "verify"
