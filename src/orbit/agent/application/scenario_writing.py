from collections.abc import Callable, Mapping, Sequence

from orbit.agent.application.ports import HeldScenarios, Publish
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.roles import Role, role_task
from orbit.agent.domain.scenario_writing import (
    HeldPlan,
    RepairNext,
    decide_repair,
    find_phase_lines,
    find_plan_records,
    find_plan_texts,
    is_background_task,
    word_disputed_repair,
    word_repair_capped,
    word_scenario_repair,
    word_writer_prompt,
)
from orbit.agent.domain.scenarios import StoredScenario
from orbit.protocol import (
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    Notice,
    TaskSpec,
    TaskState,
    extract_title,
)


class ScenarioWriting:
    """Queues one scenario writer's task beside each phase's tasks, at the end of the board and
    unarmed, so neither the coders nor the phase wait for it. Its prompt carries the plan the
    session holds when the phase is queued: the record's text from the tasks' proposals and the
    lines of the ``scenarios`` proposed for them, so a record that hasn't landed still reaches
    the writer. A scenario whose run couldn't start gets a writer's task to repair it, until
    its writes reach the cap."""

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
        role = self._find_writer()
        if role is None:
            return
        board = self._tasks.board
        states = [state for state in map(board.find, task_ids) if state is not None]
        plan = _hold_plan(states, self._scenarios())
        await self._queue(role_task(SCENARIO_WRITER, role, _word_prompt(phase, states, plan)))

    async def queue_repair(self, stored: StoredScenario, prompt: str) -> RepairNext:
        """Queue a writer's task with ``prompt`` to repair ``stored``, unless one pending or
        running repairs it already, its writes have reached the cap, or the role is missing or
        disabled; returns which of those :func:`decide_repair` found."""
        decided = decide_repair(stored, self._tasks.board.tasks)
        if decided == "queue":
            await self._queue_repair_task(prompt)
        return decided

    async def _queue_repair_task(self, prompt: str) -> None:
        role = self._find_writer()
        if role is not None:
            await self._queue(role_task(SCENARIO_WRITER, role, prompt))

    def _find_writer(self) -> Role | None:
        role = self._roles().get(SCENARIO_WRITER)
        return role if role is not None and role.enabled else None

    async def _queue(self, task: TaskSpec) -> None:
        await self._tasks.change(lambda board: board.add_triggered(task, SCENARIO_ORIGIN))
        self._kick(SCENARIO_WRITER)


class ScenarioRepairs:
    """Sends each scenario whose run couldn't start, or that the arbiter disputed, back to its
    writer through ``writing``, and tells the owner with ``publish``, once per scenario, of one
    whose writes reached the cap."""

    def __init__(self, writing: ScenarioWriting, publish: Publish) -> None:
        self._writing = writing
        self._publish = publish
        self._capped: frozenset[int] = frozenset()

    async def repair(self, stored: StoredScenario) -> None:
        await self._send(stored, word_scenario_repair(stored))

    async def dispute(self, stored: StoredScenario, words: str) -> None:
        """Send ``stored``, which the arbiter found wrong in ``words``, back to its writer."""
        await self._send(stored, word_disputed_repair(stored, words))

    async def _send(self, stored: StoredScenario, prompt: str) -> None:
        decided = await self._writing.queue_repair(stored, prompt)
        if decided != "capped" or stored.id in self._capped:
            return
        self._capped = self._capped | {stored.id}
        await self._publish(Notice(message=word_repair_capped(stored)))


def _hold_plan(states: Sequence[TaskState], scenarios: Sequence[StoredScenario]) -> HeldPlan:
    prompts = [state.task.prompt for state in states]
    lines = find_phase_lines(scenarios, {state.id for state in states})
    return HeldPlan(find_plan_texts(prompts), find_plan_records(prompts), lines)


def _word_prompt(phase: int, states: Sequence[TaskState], plan: HeldPlan) -> str:
    tasks = [(state.id, extract_title(state.task.prompt)) for state in states]
    return word_writer_prompt(phase, tasks, plan)
