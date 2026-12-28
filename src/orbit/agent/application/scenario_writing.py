from collections.abc import Callable, Mapping, Sequence

from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.roles import Role, role_task
from orbit.agent.domain.scenario_writing import find_plan_records, word_writer_prompt
from orbit.protocol import SCENARIO_ORIGIN, SCENARIO_WRITER, TaskState, extract_title


class ScenarioWriting:
    """Queues one scenario writer's task beside each phase's tasks, at the end of the board and
    unarmed, so neither the coders nor the phase wait for it."""

    def __init__(
        self, tasks: Tasks, roles: Callable[[], Mapping[str, Role]], kick: Callable[[str], None]
    ) -> None:
        self._tasks = tasks
        self._roles = roles
        self._kick = kick

    def is_writing(self, task_id: str) -> bool:
        found = self._tasks.board.find(task_id)
        return found is not None and found.task.role == SCENARIO_WRITER

    async def queue_phase(self, task_ids: Sequence[str], phase: int) -> None:
        role = self._roles().get(SCENARIO_WRITER)
        if role is None or not role.enabled:
            return
        board = self._tasks.board
        states = [state for state in map(board.find, task_ids) if state is not None]
        task = role_task(SCENARIO_WRITER, role, _word_prompt(phase, states))
        await self._tasks.change(lambda board: board.add_triggered(task, SCENARIO_ORIGIN))
        self._kick(SCENARIO_WRITER)


def _word_prompt(phase: int, states: Sequence[TaskState]) -> str:
    tasks = [(state.id, extract_title(state.task.prompt)) for state in states]
    plans = find_plan_records([state.task.prompt for state in states])
    return word_writer_prompt(phase, tasks, plans)
