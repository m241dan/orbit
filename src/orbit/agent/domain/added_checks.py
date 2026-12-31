from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from orbit.agent.domain.checks import CONFIG_PATH, ConfiguredChecks
from orbit.agent.domain.verification import StepFailure, VerificationStep, step_list

MAX_CONFIG_BYTES: Final = 1_000_000

CONFIG_STEP: Final = VerificationStep(CONFIG_PATH, ())


@dataclass(frozen=True)
class AddedChecks:
    """The task checks the work's config adds or edits, ``steps``, run as it writes them before
    it lands, and the steps naming a set it adds or edits, ``set_steps``, which aren't."""

    steps: tuple[VerificationStep, ...] = ()
    set_steps: tuple[VerificationStep, ...] = ()


NO_ADDED_CHECKS: Final = AddedChecks()


@dataclass(frozen=True)
class ChecksUnloadable:
    error: str


type WorkChecks = AddedChecks | ChecksUnloadable


def find_added_checks(
    base_steps: Iterable[VerificationStep], work_steps: Iterable[VerificationStep]
) -> AddedChecks:
    changed = _find_changed(base_steps, work_steps)
    return AddedChecks(
        tuple(step for step in changed if step.set is None),
        tuple(step for step in changed if step.set is not None),
    )


def _find_changed(
    base_steps: Iterable[VerificationStep], work_steps: Iterable[VerificationStep]
) -> tuple[VerificationStep, ...]:
    base = {step.name: step for step in base_steps}
    return tuple(step for step in work_steps if base.get(step.name) != step)


def list_configured_steps(checks: ConfiguredChecks) -> tuple[VerificationStep, ...]:
    return (*checks.task_checks, *(step for check_set in checks.sets for step in check_set.steps))


def list_added_steps(work: WorkChecks) -> tuple[VerificationStep, ...]:
    return work.steps if isinstance(work, AddedChecks) else ()


def list_unrun_set_steps(work: WorkChecks) -> tuple[str, ...]:
    return tuple(step.name for step in work.set_steps) if isinstance(work, AddedChecks) else ()


def refuse_unloadable(work: WorkChecks) -> StepFailure | None:
    if isinstance(work, AddedChecks):
        return None
    return StepFailure(CONFIG_STEP, word_checks_unloadable(work.error))


def word_checks_unloadable(error: str) -> str:
    return (
        f"{CONFIG_PATH} doesn't load, so the checks it sets can't run: {error}. Fix it so it"
        " loads; every check it adds or edits must pass before the work lands."
    )


def word_config_too_large(size: int) -> str:
    return f"it holds {size} bytes, past {MAX_CONFIG_BYTES}"


def word_config_unread(error: str) -> str:
    return f"git couldn't read it: {error}"


def word_unrun_set_steps(names: Sequence[str]) -> str:
    return (
        f"Not run: {step_list(names)}, added or edited in {CONFIG_PATH}, name a set; only"
        " task checks, the steps in no set, run before the work lands."
    )


def word_set_step_unchecked(name: str) -> str:
    return (
        f"{step_list([name])} names a set in your {CONFIG_PATH}; run_check doesn't run set"
        " steps, only task checks, the steps in no set."
    )


def add_unrun_note(reply: str, work: WorkChecks) -> str:
    names = list_unrun_set_steps(work)
    return f"{reply}\n\n{word_unrun_set_steps(names)}" if names else reply


def add_unloadable_note(reply: str, work: WorkChecks) -> str:
    if isinstance(work, AddedChecks):
        return reply
    return f"{reply}\n\n{word_checks_unloadable(work.error)}"
