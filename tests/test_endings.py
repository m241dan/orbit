import pytest

from orbit.agent.domain.endings import (
    BUG,
    STATUSES,
    Recheck,
    TurnFailure,
    UnverifiedEnding,
    bug,
    end_unverified,
    error,
    gave_up,
    out_of_time,
    run_ending,
    task_ending,
    timeout_ending,
)
from orbit.agent.domain.verification import (
    Killed,
    StepFailure,
    VerificationStep,
    failure_reason,
    failure_report,
    word_kill,
)
from orbit.protocol import AGENT_FAILED, TIMED_OUT


def test_giving_up_is_headed_by_the_reasons_first_line_and_keeps_it_whole() -> None:
    reason = "The spec contradicts itself.\nIt asks for both."
    assert gave_up(reason) == ("Gave up: The spec contradicts itself.", reason)


def test_giving_up_without_a_reason_says_just_that() -> None:
    assert gave_up("") == ("Gave up", "")


def test_an_error_is_headed_by_the_messages_first_line_and_keeps_it_whole() -> None:
    message = "git worktree add failed\nno space left"
    assert error(message) == ("Error: git worktree add failed", message)


def test_a_bug_keeps_the_exceptions_text() -> None:
    assert bug(ValueError("boom")) == (BUG, "boom")


def test_a_run_that_errs_without_a_message_says_what_its_phase_means() -> None:
    assert run_ending("error", "assigned", "", None) == (
        "Error: The agent exited before fetching its task",
        "The agent exited before fetching its task",
    )


def test_a_crash_without_a_message_says_the_process_ended_in_an_error() -> None:
    assert run_ending("error", "crashed", "", None) == (
        "Error: The agent's process ended in an error",
        "The agent's process ended in an error",
    )


def test_a_run_that_errs_gives_its_message() -> None:
    assert run_ending("error", "working", "", "agent-1 ran out of time (5 minutes).") == (
        "Error: agent-1 ran out of time (5 minutes).",
        "agent-1 ran out of time (5 minutes).",
    )


def test_a_run_that_gave_up_gives_the_agents_reason() -> None:
    assert run_ending("gave_up", "gave_up", "Too vague.", None) == (
        "Gave up: Too vague.",
        "Too vague.",
    )


def test_a_run_that_completed_has_no_reason() -> None:
    assert run_ending("completed", "done", "", None) == ("", "")


def test_each_phase_ends_its_task_as_its_status() -> None:
    assert STATUSES == {
        "assigned": "error",
        "working": "error",
        "verifying": "error",
        "done": "completed",
        "fallback": "unverified",
        "gave_up": "gave_up",
        "crashed": "error",
        "proposed": "unverified",
        "habitat": "pending",
        "appealed": "pending",
        "unchecked": "pending",
    }


def test_a_fallback_after_a_failure_ends_unverified_for_that_step() -> None:
    step = VerificationStep("Lint", ("ruff", "check"))
    ending = task_ending("fallback", StepFailure(step, "E501"), "", None)
    assert ending == ("unverified", failure_reason(step, "E501"))


def test_a_need_of_the_habitat_leaves_its_task_pending_with_no_reason_of_its_own() -> None:
    assert task_ending("habitat", None, "", None) == ("pending", ("", ""))


def test_a_habitat_proposal_ends_unverified_with_no_reason() -> None:
    assert task_ending("proposed", None, "", None) == ("unverified", ("", ""))


def test_a_fallback_without_a_failure_ends_unverified_with_no_reason() -> None:
    assert task_ending("fallback", None, "", None) == ("unverified", ("", ""))


LINT = VerificationStep("Lint", ("ruff", "check"))


@pytest.mark.parametrize(
    ("failure", "recheck", "expected"),
    [
        (Killed(LINT), "first_run", UnverifiedEnding(word_kill(LINT), "", None)),
        (Killed(LINT), "after_rebase", UnverifiedEnding(word_kill(LINT), "", None)),
        (
            StepFailure(LINT, "E501"),
            "first_run",
            UnverifiedEnding(
                "Lint failed", failure_report(LINT, "E501"), StepFailure(LINT, "E501")
            ),
        ),
        (
            StepFailure(LINT, "E501"),
            "after_rebase",
            UnverifiedEnding(
                "Lint failed after rebasing",
                failure_report(LINT, "E501"),
                StepFailure(LINT, "E501"),
            ),
        ),
    ],
)
def test_an_unverified_ending_carries_a_failure_for_a_fix_but_not_a_kill(
    failure: StepFailure | Killed,
    recheck: Recheck,
    expected: UnverifiedEnding,
) -> None:
    assert end_unverified(failure, recheck) == expected


def test_other_phases_end_as_their_run_ended() -> None:
    step = VerificationStep("Lint", ("ruff", "check"))
    assert task_ending("gave_up", None, "Too vague.", None) == (
        "gave_up",
        run_ending("gave_up", "gave_up", "Too vague.", None),
    )
    assert task_ending("working", StepFailure(step, "E501"), "", "boom") == (
        "error",
        run_ending("error", "working", "", "boom"),
    )
    assert task_ending("done", None, "", None) == ("completed", ("", ""))


@pytest.mark.parametrize(("minutes", "shown"), [(2, "2"), (2.0, "2"), (0.5, "0.5")])
def test_out_of_time_names_who_and_their_minutes(minutes: float, shown: str) -> None:
    assert out_of_time("agent-3", minutes) == f"agent-3 ran out of time ({shown} minutes)."


def test_a_timeout_after_the_deadline_expired_is_running_out_of_time() -> None:
    ending = timeout_ending(True, 2, "agent-3", TimeoutError("pipe timed out"))
    assert ending == TurnFailure(TIMED_OUT, "agent-3 ran out of time (2 minutes).")


@pytest.mark.parametrize(("expired", "minutes"), [(False, 2), (False, None), (True, None)])
def test_a_timeout_the_deadline_didnt_cause_is_a_failure(
    expired: bool, minutes: float | None
) -> None:
    ending = timeout_ending(expired, minutes, "agent-3", TimeoutError("pipe timed out"))
    assert ending == TurnFailure(AGENT_FAILED, "pipe timed out")
