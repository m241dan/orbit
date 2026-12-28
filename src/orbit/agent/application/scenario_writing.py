from collections.abc import Callable, Mapping, Sequence

from orbit.agent.application.ports import HeldScenarios
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.roles import Role, role_task
from orbit.agent.domain.scenario_writing import (
    HeldPlan,
    find_phase_lines,
    find_plan_records,
    find_plan_texts,
    is_background_task,
    word_writer_prompt,
)
from orbit.agent.domain.scenarios import StoredScenario
from orbit.protocol import SCENARIO_ORIGIN, SCENARIO_WRITER, TaskState, extract_title


class ScenarioWriting:
    """Queues one scenario writer's task beside each phase's tasks, at the end of the board and
    unarmed, so neither the coders nor the phase wait for it. Its prompt carries the plan the
    session holds when the phase is queued: the record's text from the tasks' proposals and the
    lines of the ``scenarios`` proposed for them, so a record that hasn't landed still reaches
    the writer."""

    def __init__(
        self,
        tasks: Tasks,
        roles: Callable[[], Mapping[str, Role]],
        kick: Callable[[str], None],
        scenarios: HeldScenarios,
    ) -> None:
        self._tasks = tasks
        self._roles = roles
        self._kick = kick
        self._scenarios = scenarios

    def is_writing(self, task_id: str) -> bool:
        found = self._tasks.board.find(task_id)
        return found is not None and is_background_task(found)

    async def queue_phase(self, task_ids: Sequence[str], phase: int) -> None:
        role = self._roles().get(SCENARIO_WRITER)
        if role is None or not role.enabled:
            return
        board = self._tasks.board
        states = [state for state in map(board.find, task_ids) if state is not None]
        plan = _hold_plan(states, self._scenarios())
        task = role_task(SCENARIO_WRITER, role, _word_prompt(phase, states, plan))
        await self._tasks.change(lambda board: board.add_triggered(task, SCENARIO_ORIGIN))
        self._kick(SCENARIO_WRITER)


def _hold_plan(states: Sequence[TaskState], scenarios: Sequence[StoredScenario]) -> HeldPlan:
    prompts = [state.task.prompt for state in states]
    lines = find_phase_lines(scenarios, {state.id for state in states})
    return HeldPlan(find_plan_texts(prompts), find_plan_records(prompts), lines)


def _word_prompt(phase: int, states: Sequence[TaskState], plan: HeldPlan) -> str:
    tasks = [(state.id, extract_title(state.task.prompt)) for state in states]
    return word_writer_prompt(phase, tasks, plan)
