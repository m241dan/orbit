from orbit.agent.domain.agent_task import STOP

UNCHECKED_WAIT = "Waiting: Orbit couldn't check the work, which is kept to check again"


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
