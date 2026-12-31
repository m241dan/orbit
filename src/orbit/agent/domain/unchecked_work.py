from typing import Literal

from orbit.agent.domain.agent_task import STOP
from orbit.agent.domain.endings import Ending, error
from orbit.protocol import CUT_SHORT_STATUSES, STILL_TO_RUN_STATUSES, TaskState, TaskStatus

UncheckedEnd = Literal["kept", "failed"]

UNCHECKED_WAIT = "Waiting: Orbit couldn't check the work, which is kept to check again"
UNCHECKED_AGAIN = "Orbit couldn't make a checkout of its own to check the work again"


def word_unchecked_reply(failure: str) -> str:
    return (
        f"Orbit couldn't make a checkout of its own to check your work: {failure}\n\n"
        "That's Orbit's failure, not your work's. Your work is kept, and a new agent checks it"
        f" again. {STOP}"
    )


def word_steps_unlisted(failure: str) -> str:
    return (
        f"Orbit couldn't tell from git what your work changed, to list its checks: {failure}\n\n"
        "That's Orbit's failure, not your work's. Call this again."
    )


def word_unchecked_wait(failure: str) -> tuple[str, str]:
    return UNCHECKED_WAIT, f"Orbit couldn't make a checkout of its own: {failure}"


def word_unchecked_rerun_prompt(prompt: str) -> str:
    return (
        "Your earlier attempt's work is kept in the checkout: Orbit couldn't make a checkout of its"
        " own to check it. Confirm the work is ready, then claim it again with complete_task."
        f"\n\n{prompt}"
    )


def keep_unchecked(unchecked: tuple[str, ...], task_id: str) -> tuple[str, ...]:
    return unchecked if task_id in unchecked else (*unchecked, task_id)


def drop_unchecked(unchecked: tuple[str, ...], task_id: str) -> tuple[str, ...]:
    return tuple(kept for kept in unchecked if kept != task_id)


def choose_unchecked_end(unchecked: tuple[str, ...], task_id: str) -> UncheckedEnd:
    return "failed" if task_id in unchecked else "kept"


def word_unchecked_again(failure: str) -> Ending:
    return error(
        f"{UNCHECKED_AGAIN}: {failure}\n\n"
        "The work is put aside as unverified orbit work when the next task starts; see git stash"
        " list. Edit the task to run it again."
    )


def is_ended_unchecked_again(status: TaskStatus, reason: str) -> bool:
    head = error(UNCHECKED_AGAIN)[0]
    return status == "error" and reason.startswith(f"{head}: ")


def is_left_unchecked(state: TaskState) -> bool:
    """Whether ``state`` ended in error as its rerun's claim couldn't be checked either, so it
    runs again only once edited."""
    return is_ended_unchecked_again(state.status, state.reason)


def is_fix_left_unlanded(status: TaskStatus, reason: str) -> bool:
    """Whether a fix that ended with ``status`` and ``reason`` won't run again on its own, so the
    holds waiting on it hear it unlanded."""
    return status not in CUT_SHORT_STATUSES or is_ended_unchecked_again(status, reason)


def is_to_run_again(state: TaskState) -> bool:
    return state.status in STILL_TO_RUN_STATUSES and not is_left_unchecked(state)
