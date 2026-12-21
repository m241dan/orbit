"""Why a task ended other than completed: a line for the board, and the full text.

Each ending is a ``(reason, detail)`` pair; the detail is ``""`` when the reason says it all.
Work that timed out ends with an error code and message instead, saying whether its role's time
ran out.
"""

from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.agent_task import Phase
from orbit.agent.domain.verification import Killed, VerificationStep, failure_reason
from orbit.protocol import AGENT_FAILED, TIMED_OUT, TaskStatus, extract_title

Ending = tuple[str, str]
"""Why a task ended: the reason in a line, and its detail in full."""

Recheck = Literal["first_run", "after_rebase"]
"""Which run of the checks ended a task unverified: its agent's, or the recheck of its work
after a rebase."""


@dataclass(frozen=True)
class UnverifiedEnding:
    """Why a task ended unverified, in a line (``reason``) and in full (``detail``), and the
    failure it ``carries`` for a fix: none for a step the system killed, as a fix can't mend the
    machine."""

    reason: str
    detail: str
    carries: tuple[VerificationStep, str] | None


STOPPED_BY_YOU = "Stopped by you"
"""Why a task the user stopped, with ctrl+s or by cancelling its agent, is cancelled."""
REVIEW_STOPPED_BY_YOU = "Review stopped by you"
"""Why a review whose reviewer the user cancelled is cancelled."""
CANCELLED = "Cancelled"
"""Why a task cancelled any other way, such as by orbit quitting, is cancelled."""
BUG = "Error: orbit hit a bug running this task"
"""Why a task whose run broke on something orbit didn't expect ends in error."""
INTERRUPTED = "Interrupted: orbit stopped while it ran"
"""Why a task that was running when orbit stopped is cancelled."""
QUEUED_BEFORE_LENSES = "Cancelled: queued for the reviewer before lens reviewers"
"""Why a review that was waiting in a session saved before lens reviewers was cancelled as the
session was upgraded: its prompt is for the reviewer as it was."""
QUEUED_FOR_RETIRED_ROLE = "Cancelled: queued for a role orbit no longer ships"
"""Why a task that was waiting for a built-in role orbit no longer ships, such as the
super-reviewer, is cancelled as its session opens: no agent can take it."""
CANCELLED_AT_UPGRADE = frozenset({QUEUED_BEFORE_LENSES, QUEUED_FOR_RETIRED_ROLE})
"""Why the tasks an upgrade cancels as their session opens are cancelled."""
WORK_GONE = "The work it fixes isn't in the coder's tree any more; look for it in git stash list."
"""Why a fix whose tree no longer holds the work it fixes gives up before an agent starts."""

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
}
"""What a task ends as when its agent's run leaves its work in each phase."""

PHASE_ERRORS: dict[Phase, str] = {
    "assigned": "The agent exited before fetching its task",
    "working": "The agent stopped before finishing its task",
    "verifying": "The agent stopped while orbit checked its work",
    "crashed": "The agent's process ended in an error",
}
"""What went wrong when an agent's run ends in a phase that's an error, without a message."""


def gave_up(reason: str) -> Ending:
    """Why a task ended because its agent gave up, for ``reason``."""
    return _headed("Gave up", reason), reason


def explain_unlanded(reason: str) -> Ending:
    """Why a task ended with its habitat proposal not landed, for ``reason``."""
    return _headed("Not landed", reason), reason


def error(message: str) -> Ending:
    """Why a task ended in error, as ``message`` says."""
    return _headed("Error", message), message


def bug(exc: BaseException) -> Ending:
    """Why a task ended in error when its run broke on ``exc``."""
    return BUG, str(exc)


def out_of_time(who: str, minutes: float) -> str:
    """The error saying ``who`` ran out of their role's ``minutes``."""
    return f"{who} ran out of time ({minutes:g} minutes)."


def timeout_ending(
    expired: bool, minutes: float | None, who: str, exc: TimeoutError
) -> tuple[str, str]:
    """The error code and message for ``who``'s work that raised ``exc``: they ran out of their
    role's ``minutes`` only if its deadline ``expired``, as the work can raise a TimeoutError of
    its own."""
    if minutes is None or not expired:
        return AGENT_FAILED, str(exc)
    return TIMED_OUT, out_of_time(who, minutes)


def run_ending(status: TaskStatus, phase: Phase, given_up: str, failed: str | None) -> Ending:
    """Why an agent's run that left its work in ``phase`` ended its task as ``status``, other
    than for failing verification: the agent ``given_up`` for that reason, or the error message
    ``failed`` (or else what the phase says went wrong). Nothing for any other."""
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
    """The status a task ends as when its agent's run leaves its work in ``phase``, and why: the
    step that last ``failure`` if it fell back for one, or was killed every time it ran, or else
    how the run ended, the agent ``given_up`` for that reason or with the error message
    ``failed``."""
    status = STATUSES[phase]
    if status == "unverified" and failure is not None:
        return status, _explain_failure(failure)
    return status, run_ending(status, phase, given_up, failed)


def end_unverified(
    failure: tuple[VerificationStep, str] | Killed, recheck: Recheck
) -> UnverifiedEnding:
    """Why a task ended unverified for ``failure`` in the ``recheck`` it came from: a killed step
    ends it with its reason and nothing for a fix, a failed step with what failed, carried for a
    fix."""
    if isinstance(failure, Killed):
        return UnverifiedEnding(failure.reason, "", None)
    reason, detail = failure_reason(*failure, rebased=recheck == "after_rebase")
    return UnverifiedEnding(reason, detail, failure)


def _explain_failure(failure: tuple[VerificationStep, str] | Killed) -> Ending:
    """Why a task ended unverified for ``failure``: a step failed, or was killed."""
    ending = end_unverified(failure, "first_run")
    return ending.reason, ending.detail


def _headed(heading: str, text: str) -> str:
    """``heading``, followed by the first line of ``text`` if it has one."""
    line = extract_title(text)
    return f"{heading}: {line}" if line else heading
