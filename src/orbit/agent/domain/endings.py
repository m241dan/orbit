from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.agent_task import Phase
from orbit.agent.domain.verification import Killed, VerificationStep, failure_reason
from orbit.protocol import AGENT_FAILED, TIMED_OUT, TaskStatus, extract_title

Ending = tuple[str, str]

Recheck = Literal["first_run", "after_rebase"]


@dataclass(frozen=True)
class UnverifiedEnding:
    reason: str
    detail: str
    carries: tuple[VerificationStep, str] | None


STOPPED_BY_YOU = "Stopped by you"
REVIEW_STOPPED_BY_YOU = "Review stopped by you"
CANCELLED = "Cancelled"
BUG = "Error: orbit hit a bug running this task"
INTERRUPTED = "Interrupted: orbit stopped while it ran"
QUEUED_BEFORE_LENSES = "Cancelled: queued for the reviewer before lens reviewers"
QUEUED_FOR_RETIRED_ROLE = "Cancelled: queued for a role orbit no longer ships"
WORK_GONE = "The work it fixes isn't in the coder's tree any more; look for it in git stash list."

STATUSES: dict[Phase, TaskStatus] = {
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
}

PHASE_ERRORS: dict[Phase, str] = {
    "assigned": "The agent exited before fetching its task",
    "working": "The agent stopped before finishing its task",
    "verifying": "The agent stopped while orbit checked its work",
    "crashed": "The agent's process ended in an error",
}


def gave_up(reason: str) -> Ending:
    return _headed("Gave up", reason), reason


def explain_unlanded(reason: str) -> Ending:
    return _headed("Not landed", reason), reason


def error(message: str) -> Ending:
    return _headed("Error", message), message


def bug(exc: BaseException) -> Ending:
    return BUG, str(exc)


def out_of_time(who: str, minutes: float) -> str:
    return f"{who} ran out of time ({minutes:g} minutes)."


@dataclass(frozen=True)
class TurnFailure:
    """Why an agent's turn failed: the error's ``code`` and its ``message``."""

    code: str
    message: str


def timeout_ending(
    expired: bool, minutes: float | None, who: str, exc: TimeoutError
) -> TurnFailure:
    if minutes is None or not expired:
        return TurnFailure(AGENT_FAILED, str(exc))
    return TurnFailure(TIMED_OUT, out_of_time(who, minutes))


def run_ending(status: TaskStatus, phase: Phase, given_up: str, failed: str | None) -> Ending:
    match status:
        case "gave_up":
            return gave_up(given_up)
        case "error":
            return error(failed or PHASE_ERRORS[phase])
    return "", ""


def task_ending(
    phase: Phase,
    failure: tuple[VerificationStep, str] | Killed | None,
    given_up: str,
    failed: str | None,
) -> tuple[TaskStatus, Ending]:
    status = STATUSES[phase]
    if status == "unverified" and failure is not None:
        return status, _explain_failure(failure)
    return status, run_ending(status, phase, given_up, failed)


def end_unverified(
    failure: tuple[VerificationStep, str] | Killed, recheck: Recheck
) -> UnverifiedEnding:
    if isinstance(failure, Killed):
        return UnverifiedEnding(failure.reason, "", None)
    reason, detail = failure_reason(*failure, rebased=recheck == "after_rebase")
    return UnverifiedEnding(reason, detail, failure)


def _explain_failure(failure: tuple[VerificationStep, str] | Killed) -> Ending:
    ending = end_unverified(failure, "first_run")
    return ending.reason, ending.detail


def _headed(heading: str, text: str) -> str:
    line = extract_title(text)
    return f"{heading}: {line}" if line else heading
