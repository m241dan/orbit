from collections.abc import Callable, Mapping, Sequence

from orbit.agent.application.ports import HiddenFilesUnread, ReadFailed, StoreFailed
from orbit.agent.application.scenarios import Scenarios, ScenarioTransition
from orbit.agent.application.set_runs import SetResult, SetRuns
from orbit.agent.domain.scenario_runs import (
    build_scenario_set,
    find_ready_scenarios,
    list_landed_tasks,
    list_removed_needs,
    list_unrun_scenarios,
    read_scenario_verdicts,
    word_scenario_files_unread,
)
from orbit.agent.domain.scenarios import (
    LoadedScenario,
    ScenarioRunResult,
    StoredScenario,
    is_retired,
    parse_scenario_name,
    record_scenario_run,
)
from orbit.agent.domain.verification import SCENARIO_SET
from orbit.execution.crew import Crew
from orbit.protocol import TaskState
from orbit.tracing import AttributeKey, SpanEventName, current_span


def _record_as(result: ScenarioRunResult) -> ScenarioTransition:
    def record(stored: StoredScenario) -> StoredScenario:
        return record_scenario_run(stored, result)

    return record


class ScenarioRuns:
    """Orbit's own ``scenarios`` set, made from the ready ones of ``scenarios``, whose needs land
    as the tasks ``tasks`` gives say, and run by the set runs ``sets`` gives, if any. Their
    commands are read from the store in the background, which :meth:`close` stops."""

    def __init__(
        self,
        scenarios: Scenarios,
        tasks: Callable[[], Sequence[TaskState]],
        sets: Callable[[], SetRuns | None],
    ) -> None:
        self._scenarios = scenarios
        self._tasks = tasks
        self._sets = sets
        self._loading = Crew()

    async def read_hidden_files(self, set_name: str, step_name: str) -> Mapping[str, str]:
        """The files of the scenario the step ``step_name`` of the ``scenarios`` set runs; none
        for any other set. Raises :class:`HiddenFilesUnread` for a scenario missing or retired."""
        if set_name != SCENARIO_SET:
            return {}
        scenario_id = parse_scenario_name(step_name)
        try:
            loaded = None if scenario_id is None else await self._scenarios.load(scenario_id)
        except ReadFailed as error:
            raise HiddenFilesUnread(str(error)) from error
        if loaded is None or is_retired(loaded.stored):
            raise HiddenFilesUnread(word_scenario_files_unread(step_name))
        return loaded.written.files

    def fire(self, trigger: str) -> bool:
        """Run the scenarios ready now, as a fired set runs, once their commands are read from
        the store, and say whether any were ready."""
        ready = self._find_ready()
        if self._sets() is None or not ready:
            return False
        self._loading.start(self._run(ready, trigger))
        return True

    async def close(self) -> None:
        """Stop reading the commands of the scenarios fired, leaving their run unstarted."""
        await self._loading.close()

    async def _run(self, ready: Sequence[StoredScenario], trigger: str) -> None:
        loaded = await self._load_all(ready)
        sets = self._sets()
        if sets is None or not loaded:
            return
        sets.use_sets((build_scenario_set(loaded),))
        sets.run(SCENARIO_SET, trigger)

    async def _load_all(self, ready: Sequence[StoredScenario]) -> tuple[LoadedScenario, ...]:
        loaded = [await self._load(stored.id) for stored in ready]
        return tuple(
            found for found in loaded if found is not None and not is_retired(found.stored)
        )

    async def _load(self, scenario_id: int) -> LoadedScenario | None:
        try:
            return await self._scenarios.load(scenario_id)
        except ReadFailed as error:
            current_span().event(
                SpanEventName.SCENARIO_UNREAD,
                {AttributeKey.SCENARIO_ID: scenario_id, "error": str(error)},
            )
            return None

    def count_ready(self) -> int:
        return len(self._find_ready())

    def _find_ready(self) -> tuple[StoredScenario, ...]:
        scenarios, tasks = self._scenarios.stored, self._tasks()
        landed = list_landed_tasks(tasks)
        return find_ready_scenarios(scenarios, landed, list_removed_needs(scenarios, tasks))

    async def hear(self, result: SetResult) -> None:
        """Record what each scenario of a ``scenarios`` run came out as; a step killed or
        unstarted is only noted on the span, and a scenario whose save fails is skipped."""
        if result.check_set.name != SCENARIO_SET:
            return
        for scenario_id, verdict in list_unrun_scenarios(result.verdicts):
            current_span().event(
                SpanEventName.SCENARIO_UNRUN,
                {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_VERDICT: verdict},
            )
        for scenario_id, run_result in read_scenario_verdicts(result.verdicts):
            await self._record(scenario_id, run_result)

    async def _record(self, scenario_id: int, result: ScenarioRunResult) -> None:
        try:
            await self._scenarios.change(scenario_id, _record_as(result))
        except StoreFailed as error:
            current_span().event(
                SpanEventName.SCENARIO_UNSAVED,
                {AttributeKey.SCENARIO_ID: scenario_id, "error": str(error)},
            )
