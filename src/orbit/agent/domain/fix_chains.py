from collections.abc import Callable

from orbit.protocol import TaskState


def list_fixed_chain(task_id: str, find: Callable[[str], TaskState | None]) -> tuple[str, ...]:
    """The ids of task ``task_id`` and of the tasks it fixes, up the chain of fixes toward its
    root, stopping before a task ``find`` doesn't find or one already in the chain."""
    state = find(task_id)
    return () if state is None else list_fixed_from(state, find)


def list_fixed_from(state: TaskState, find: Callable[[str], TaskState | None]) -> tuple[str, ...]:
    """The ids of ``state``, whether or not ``find`` finds it, and of the tasks it fixes, up the
    chain of fixes toward its root, stopping before a task ``find`` doesn't find or one already in
    the chain."""
    return _follow_fixes(state.fixes, find, (state.id,))


def _follow_fixes(
    task_id: str | None, find: Callable[[str], TaskState | None], chain: tuple[str, ...]
) -> tuple[str, ...]:
    if task_id is None or task_id in chain:
        return chain
    state = find(task_id)
    if state is None:
        return chain
    return _follow_fixes(state.fixes, find, (*chain, task_id))
