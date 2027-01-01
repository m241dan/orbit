from collections.abc import Callable
from typing import Literal

from orbit.protocol import TaskState

MissingLink = Literal["left_out", "kept"]
"""Whether a chain of fixes ends before the first task ``find`` doesn't find, or with its id."""


def list_fixed_chain(task_id: str, find: Callable[[str], TaskState | None]) -> tuple[str, ...]:
    """The ids of task ``task_id`` and of the tasks it fixes, up the chain of fixes toward its
    root, stopping before a task ``find`` doesn't find or one already in the chain."""
    return _follow_fixes(task_id, find, (), "left_out")


def list_fixed_from(state: TaskState, find: Callable[[str], TaskState | None]) -> tuple[str, ...]:
    """The ids of ``state``, whether or not ``find`` finds it, and of the tasks it fixes, up the
    chain of fixes toward its root, stopping before a task ``find`` doesn't find or one already in
    the chain."""
    return _follow_fixes(state.fixes, find, (state.id,), "left_out")


def find_root_on_board(state: TaskState, find: Callable[[str], TaskState | None]) -> TaskState:
    """The deepest task up the chain of fixes from ``state`` that ``find`` still finds, or
    ``state`` itself when it finds none of them."""
    root = find(_follow_fixes(state.fixes, find, (state.id,), "left_out")[-1])
    return state if root is None else root


def find_root_id_even_removed(task_id: str, find: Callable[[str], TaskState | None]) -> str:
    """The id of the task the chain of fixes from task ``task_id`` started from: the chain's
    last, or the first task up it that ``find`` doesn't find, since a task removed from the board
    still keeps its id where others, such as a pair, recorded it."""
    return _follow_fixes(task_id, find, (), "kept")[-1]


def _follow_fixes(
    task_id: str | None,
    find: Callable[[str], TaskState | None],
    chain: tuple[str, ...],
    missing: MissingLink,
) -> tuple[str, ...]:
    if task_id is None or task_id in chain:
        return chain
    state = find(task_id)
    if state is None:
        return chain if missing == "left_out" else (*chain, task_id)
    return _follow_fixes(state.fixes, find, (*chain, task_id), missing)
