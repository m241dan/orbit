from typing import Literal

from orbit.agent.domain.agent_task import STOP
from orbit.agent.domain.endings import Ending, error
from orbit.protocol import TaskState

UncheckedEnd = Literal["kept", "failed"]

UNCHECKED_WAIT = "Waiting: Orbit couldn't check the work, which is kept to check again"
UNCHECKED_AGAIN = "Orbit couldn't make a checkout of its own to check the work again"


def word_unchecked_reply(failure: str) -> str:
    return (
        f"Orbit couldn't make a checkout of its own to check your work: {failure}\n\n"
        "That's Orbit's failure, not your work's. Your work is kept, and a new agent checks it"
        f" again. {STOP}"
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


def is_left_unchecked(state: TaskState) -> bool:
    """Whether ``state`` ended in error as its rerun's claim couldn't be checked either, so it
    runs again only once edited."""
    head = error(UNCHECKED_AGAIN)[0]
    return state.status == "error" and state.reason.startswith(f"{head}: ")
