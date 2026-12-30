from collections.abc import Sequence

from orbit.agent.domain.fix_chains import list_fixed_chain
from orbit.agent.domain.proofs import has_landed_work
from orbit.protocol import TaskState


def fill_landed_fixes(tasks: Sequence[TaskState]) -> tuple[TaskState, ...]:
    """``tasks``, saved before tasks recorded their ``landed_fix``, with each completed one
    without landed work of its own naming the first task in run order with landed work that
    fixes it, directly or down the chain of fixes."""
    by_id = {state.id: state for state in tasks}
    landed_by = {
        fixed: state.id
        for state in reversed(tasks)
        if has_landed_work(state)
        for fixed in list_fixed_chain(state.id, by_id.get)[1:]
    }
    return tuple(_fill_landed_fix(state, landed_by.get(state.id)) for state in tasks)


def _fill_landed_fix(state: TaskState, fix: str | None) -> TaskState:
    if fix is None or state.status != "completed" or has_landed_work(state):
        return state
    return state.model_copy(update={"landed_fix": fix})
