from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from orbit.agent.application.ports import HiddenFilesUnread, ReadFailed, StoreFailed
from orbit.agent.application.scenarios import Scenarios, ScenarioTransition
from orbit.agent.application.set_runs import SetResult, SetRuns
from orbit.agent.domain.scenario_runs import (
    UNFIRED_VERSION,
    ScenarioVersion,
    build_scenario_set,
    capture_versions,
    find_ready_scenarios,
    is_same_version,
    keep_latest_fires,
    list_landed_tasks,
    list_removed_needs,
    list_unrun_scenarios,
    read_scenario_verdicts,
    record_scenario_version,
    word_scenario_changed,
    word_scenario_files_unread,
)
from orbit.agent.domain.scenarios import (
    LoadedScenario,
    ScenarioCommand,
    ScenarioFiles,
    ScenarioRefused,
    ScenarioRunResult,
    StoredScenario,
    is_retired,
    name_scenario,
    parse_scenario_name,
)
from orbit.agent.domain.verification import SCENARIO_SET, VerificationStep
from orbit.execution.crew import Crew
from orbit.protocol import TaskState
from orbit.tracing import AttributeKey, SpanEventName, current_span


def _record_as(
    written: ScenarioFiles, snapshot: ScenarioVersion, result: ScenarioRunResult
) -> ScenarioTransition:
    def record(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
        return record_scenario_version(LoadedScenario(stored, written), snapshot, result)

    return record


@dataclass(frozen=True)
class FiredRun:
    """A run fired with the set whose ``steps`` are these very objects, and the ``versions`` of
    its scenarios then, by step name."""

    steps: tuple[VerificationStep, ...]
    versions: Mapping[str, ScenarioVersion]

    def has_step(self, step: VerificationStep) -> bool:
        return any(held is step for held in self.steps)


class ScenarioRuns:
    """Orbit's own ``scenarios`` set, made from the ready ones of ``scenarios``, whose needs land
    as the tasks ``tasks`` gives say, and run by the set runs ``sets`` gives, if any. Their
    commands are read from the store in the background, which :meth:`close` stops. Each run fired
    is held with its scenarios' versions until it is heard, so a step runs, and a verdict counts,
    only for the version its run fired."""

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
        self._fired: tuple[FiredRun, ...] = ()

    async def read_hidden_files(self, set_name: str, step: VerificationStep) -> Mapping[str, str]:
        """The files of the scenario ``step`` of the ``scenarios`` set runs; none for any other
        set. Raises :class:`HiddenFilesUnread` for a scenario missing or retired, or no longer
        the version the run that took ``step`` fired, or a step of no run held."""
        if set_name != SCENARIO_SET:
            return {}
        loaded = await self._load_step(step)
        snapshot = self._find_version(step)
        if loaded is None or is_retired(loaded.stored) or snapshot is None:
            raise HiddenFilesUnread(word_scenario_files_unread(step.name))
        if not is_same_version(snapshot, loaded):
            raise HiddenFilesUnread(word_scenario_changed(step.name))
        return loaded.written.files

    async def _load_step(self, step: VerificationStep) -> LoadedScenario | None:
        scenario_id = parse_scenario_name(step.name)
        try:
            return None if scenario_id is None else await self._scenarios.load(scenario_id)
        except ReadFailed as error:
            raise HiddenFilesUnread(str(error)) from error

    def _find_version(self, step: VerificationStep) -> ScenarioVersion | None:
        found = next((fired for fired in self._fired if fired.has_step(step)), None)
        return None if found is None else found.versions.get(step.name)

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
        commands = await self._read_commands(ready)
        sets = self._sets()
        if sets is None or not commands:
            return
        check_set = build_scenario_set(commands)
        fired = FiredRun(check_set.steps, capture_versions(commands))
        self._fired = keep_latest_fires(self._fired, fired)
        sets.use_sets((check_set,))
        sets.run(SCENARIO_SET, trigger)

    async def _read_commands(self, ready: Sequence[StoredScenario]) -> tuple[ScenarioCommand, ...]:
        try:
            commands = await self._scenarios.read_commands([stored.id for stored in ready])
        except ReadFailed as error:
            current_span().event(
                SpanEventName.SCENARIO_UNREAD,
                {AttributeKey.SCENARIO_COUNT: len(ready), "error": str(error)},
            )
            return ()
        return tuple(command for command in commands if not is_retired(command.stored))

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
        """Record what each scenario of a ``scenarios`` run came out as, if it is still the
        version that run fired; a step killed or unstarted, or a scenario changed since, is only
        noted on the span, and a scenario whose save fails is skipped."""
        if result.check_set.name != SCENARIO_SET:
            return
        versions = self._take_fired(result.check_set.steps)
        for scenario_id, verdict in list_unrun_scenarios(result.verdicts):
            current_span().event(
                SpanEventName.SCENARIO_UNRUN,
                {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_VERDICT: verdict},
            )
        for scenario_id, run_result in read_scenario_verdicts(result.verdicts):
            snapshot = versions.get(name_scenario(scenario_id))
            if snapshot is None:
                _note_unrecorded(scenario_id, UNFIRED_VERSION)
            else:
                await self._record(scenario_id, snapshot, run_result)

    def _take_fired(self, steps: tuple[VerificationStep, ...]) -> Mapping[str, ScenarioVersion]:
        """The versions the run of ``steps`` fired, dropping it and every run fired before it,
        which have all ended; none when it isn't held."""
        held = self._fired
        found = next((n for n, fired in enumerate(held) if fired.steps is steps), None)
        if found is None:
            return {}
        self._fired = held[found + 1 :]
        return held[found].versions

    async def _record(
        self, scenario_id: int, snapshot: ScenarioVersion, result: ScenarioRunResult
    ) -> None:
        loaded = await self._load(scenario_id)
        if loaded is None:
            return
        try:
            changed = await self._scenarios.change(
                scenario_id, _record_as(loaded.written, snapshot, result)
            )
        except StoreFailed as error:
            current_span().event(
                SpanEventName.SCENARIO_UNSAVED,
                {AttributeKey.SCENARIO_ID: scenario_id, "error": str(error)},
            )
            return
        if isinstance(changed, ScenarioRefused):
            _note_unrecorded(scenario_id, changed.reason)


def _note_unrecorded(scenario_id: int, reason: str) -> None:
    current_span().event(
        SpanEventName.SCENARIO_UNRECORDED,
        {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_REASON: reason},
    )
