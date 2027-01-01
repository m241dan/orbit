from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import assert_never

from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import (
    DrawSeed,
    HiddenFilesUnread,
    ReadFailed,
    StoreFailed,
)
from orbit.agent.application.scenario_tools import note_flaky, note_unrecorded, note_unsaved
from orbit.agent.application.scenarios import Scenarios, ScenarioTransition
from orbit.agent.application.set_runs import SetResult, SetRuns
from orbit.agent.domain.scenario_history import (
    take_counted_run_step,
    take_run_step,
    take_unsent_step,
)
from orbit.agent.domain.scenario_runs import (
    CHANGED_VERSION,
    UNFIRED_VERSION,
    UNKNOWN_SCENARIO,
    AskedVersions,
    Confirm,
    Confirmations,
    FiredRun,
    Record,
    Repair,
    RunNext,
    RunVerdict,
    ScenarioVersion,
    add_fire,
    ask_confirmations,
    ask_due_confirmations,
    ask_retried_versions,
    ask_versions,
    build_scenario_set,
    can_run_scenario,
    capture_versions,
    choose_seeds,
    decide_run,
    drop_asked_versions,
    find_ready_scenarios,
    find_running_scenarios,
    find_step_version,
    find_unrecorded_reason,
    hold_confirmations,
    is_confirmed_failure,
    is_confirming,
    is_retried_run,
    is_run_result,
    is_same_state,
    is_same_version,
    list_landed_tasks,
    list_removed_needs,
    list_retried_scenarios,
    list_seed_variables,
    list_unrun_scenarios,
    merge_due_fire,
    read_recorded_run,
    read_scenario_outputs,
    read_scenario_steps,
    take_heard_fire,
    word_scenario_changed,
    word_scenario_files_unread,
)
from orbit.agent.domain.scenarios import (
    LastRun,
    LoadedScenario,
    ScenarioCommand,
    ScenarioRefused,
    ScenarioRunResult,
    StoredScenario,
    UnrecordedRunReason,
)
from orbit.agent.domain.verification import SCENARIO_SET, VerificationStep
from orbit.execution.crew import Crew
from orbit.protocol import UNSAVED_RUN, TaskState
from orbit.protocol.scenarios import name_scenario, parse_scenario_name
from orbit.tracing import AttributeKey, SpanEventName, current_span


def _record_as(
    snapshot: ScenarioVersion, result: ScenarioRunResult, at: datetime
) -> ScenarioTransition[ScenarioRefused]:
    def record(stored: StoredScenario) -> StoredScenario:
        return take_run_step(stored, snapshot, result, at)

    return record


def _count_as(reason: UnrecordedRunReason, at: datetime) -> ScenarioTransition[ScenarioRefused]:
    def count(stored: StoredScenario) -> StoredScenario:
        return take_counted_run_step(stored, reason, at)

    return count


def _count_unsent_as(at: datetime) -> ScenarioTransition[ScenarioRefused]:
    def count(stored: StoredScenario) -> StoredScenario:
        return take_unsent_step(stored, at)

    return count


type RepairScenario = Callable[[StoredScenario], Awaitable[None]]
"""Sends a scenario whose run couldn't start back to its writer."""

type HearConfirmed = Callable[[Sequence[int]], Awaitable[None]]
"""Hears the ids of the approved scenarios whose failure a second run has confirmed, from the
confirming run and each later one that still finds them failing."""


@dataclass(frozen=True)
class _HeardStep:
    """A scenario's step as a run heard it: the scenario's id, how its step came out as
    ``verdict``, the ``snapshot`` its run fired, and whether that run was ``confirming`` a
    failure."""

    scenario_id: int
    verdict: RunVerdict
    snapshot: ScenarioVersion
    confirming: bool


@dataclass(frozen=True)
class ScenarioRunParts:
    """What :class:`ScenarioRuns` works with: the ``scenarios``, the ``tasks`` on the board, the
    set runs ``sets`` gives, if any, ``repair`` and ``confirmed`` to hear what follows a run,
    ``draw_seed`` for each step's fresh seed, and ``clock`` for the time a run without a result
    is counted at."""

    scenarios: Scenarios
    tasks: Callable[[], Sequence[TaskState]]
    sets: Callable[[], SetRuns | None]
    repair: RepairScenario
    confirmed: HearConfirmed
    draw_seed: DrawSeed
    clock: Clock


class ScenarioRuns:
    """Runs orbit's own ``scenarios`` set, confirming each first failure with a second run before
    it counts; a verdict counts only for the scenario version its run fired. Each run that gives
    a scenario no result is counted with it, one whose commands can't be read or finds no set
    runs included, and one killed, unprepared or never sent to a set runs once more until
    :data:`STUCK_RUNS` of them in a row gave none. Its background reads stop on
    :meth:`close`."""

    def __init__(self, parts: ScenarioRunParts) -> None:
        self._scenarios = parts.scenarios
        self._tasks = parts.tasks
        self._sets = parts.sets
        self._repair = parts.repair
        self._confirmed = parts.confirmed
        self._draw_seed = parts.draw_seed
        self._clock = parts.clock
        self._loading = Crew()
        self._fired: tuple[FiredRun, ...] = ()
        self._confirming: Confirmations = {}
        self._asked: AskedVersions = {}
        self._reading: tuple[frozenset[int], ...] = ()

    async def read_hidden_files(self, set_name: str, step: VerificationStep) -> Mapping[str, str]:
        """The files of the scenario ``step`` of the ``scenarios`` set runs; none for any other
        set. Raises :class:`HiddenFilesUnread` for a scenario missing or settled, or no longer
        the version the run that took ``step`` fired, or a step of no run held."""
        if set_name != SCENARIO_SET:
            return {}
        loaded = await self._load_step(step)
        snapshot = find_step_version(self._fired, step)
        if loaded is None or not can_run_scenario(loaded.stored) or snapshot is None:
            raise HiddenFilesUnread(word_scenario_files_unread(step.name))
        if not is_same_version(snapshot, loaded):
            raise HiddenFilesUnread(word_scenario_changed(step.name))
        return loaded.written.files

    def read_hidden_variables(self, set_name: str, step: VerificationStep) -> Mapping[str, str]:
        """The variables of the scenario ``step`` of the ``scenarios`` set runs: the seed its run
        fired it with, alone; none for any other set. Raises :class:`HiddenFilesUnread` for a
        step of no run held."""
        if set_name != SCENARIO_SET:
            return {}
        snapshot = find_step_version(self._fired, step)
        if snapshot is None:
            raise HiddenFilesUnread(word_scenario_files_unread(step.name))
        return list_seed_variables(snapshot.seed)

    async def _load_step(self, step: VerificationStep) -> LoadedScenario | None:
        scenario_id = parse_scenario_name(step.name)
        try:
            return None if scenario_id is None else await self._scenarios.load(scenario_id)
        except ReadFailed as error:
            raise HiddenFilesUnread(str(error)) from error

    def fire(self, trigger: str) -> bool:
        """Run the scenarios ready now, as a fired set runs, once their commands are read from
        the store, and say whether any were ready."""
        ready = self._find_ready()
        if self._sets() is None or not ready:
            return False
        self._start_run(ready, trigger, {})
        return True

    def fire_retried(self, trigger: str) -> bool:
        """Run each held scenario whose last run was killed, unprepared or never sent to a set,
        below :data:`STUCK_RUNS`, that no run holds, as :meth:`hear` would have, so one whose
        retry was lost, as orbit closed first, runs; and say whether any did."""
        retried = list_retried_scenarios(self._scenarios.stored, self.running)
        if self._sets() is None or not retried:
            return False
        self._start_run(retried, trigger, ask_retried_versions(self._asked, retried))
        return True

    @property
    def running(self) -> frozenset[int]:
        """The ids of the scenarios whose commands are read to run, or that the run going or the
        run due holds."""
        sets = self._sets()
        found = (
            ()
            if sets is None
            else (sets.find_running_set(SCENARIO_SET), sets.find_due_set(SCENARIO_SET))
        )
        live = [check_set.steps for check_set in found if check_set is not None]
        return find_running_scenarios(self._fired, live).union(*self._reading)

    def _start_run(
        self, ready: Sequence[StoredScenario], trigger: str, asked: Mapping[int, ScenarioVersion]
    ) -> None:
        reading = frozenset(stored.id for stored in ready)
        self._reading = (*self._reading, reading)
        self._loading.start(self._read_and_run(reading, ready, trigger, asked))

    async def _read_and_run(
        self,
        reading: frozenset[int],
        ready: Sequence[StoredScenario],
        trigger: str,
        asked: Mapping[int, ScenarioVersion],
    ) -> None:
        try:
            await self._run(ready, trigger, asked)
        finally:
            self._reading = tuple(held for held in self._reading if held is not reading)

    async def close(self) -> None:
        """Stop reading the commands of the scenarios fired, leaving their run unstarted."""
        await self._loading.close()

    async def _run(
        self, ready: Sequence[StoredScenario], trigger: str, asked: Mapping[int, ScenarioVersion]
    ) -> None:
        commands = await self._read_commands(ready)
        sets = self._sets()
        if sets is None or commands is None:
            await self._count_unsent(ready, trigger)
        elif commands:
            self._send(commands, sets, trigger, asked)

    def _send(
        self,
        commands: Sequence[ScenarioCommand],
        sets: SetRuns,
        trigger: str,
        asked: Mapping[int, ScenarioVersion],
    ) -> None:
        built = build_scenario_set(commands)
        due = sets.find_due_set(SCENARIO_SET)
        due_steps = None if due is None else due.steps
        confirms = {**ask_due_confirmations(self._confirming, due_steps, commands), **asked}
        seeds = choose_seeds(commands, confirms, iter(self._draw_seed, None))
        fired = merge_due_fire(
            self._fired, FiredRun(built.steps, capture_versions(commands, seeds)), due_steps
        )
        going = sets.find_running_set(SCENARIO_SET)
        self._fired = add_fire(self._fired, fired, None if going is None else going.steps)
        self._confirming = hold_confirmations(
            self._confirming, (), ask_confirmations(confirms, fired), self._fired
        )
        sets.use_sets((replace(built, steps=fired.steps),))
        sets.run(SCENARIO_SET, trigger)

    async def _read_commands(
        self, ready: Sequence[StoredScenario]
    ) -> tuple[ScenarioCommand, ...] | None:
        """The commands of those of ``ready`` a step may run, or none when they can't be read."""
        try:
            commands = await self._scenarios.read_commands([stored.id for stored in ready])
        except ReadFailed as error:
            current_span().event(
                SpanEventName.SCENARIO_UNREAD,
                {AttributeKey.SCENARIO_COUNT: len(ready), AttributeKey.ERROR_MESSAGE: str(error)},
            )
            return None
        return tuple(command for command in commands if can_run_scenario(command.stored))

    async def _count_unsent(self, ready: Sequence[StoredScenario], trigger: str) -> None:
        """Count a run of each of ``ready`` never sent to a set, then run once more each that
        still gets a retry, as :meth:`hear` does; every count moves toward :data:`STUCK_RUNS`,
        past which none is retried. A count that can't be saved is only noted."""
        count = _count_unsent_as(self._clock())
        scenario_ids = [stored.id for stored in ready]
        try:
            saved = await self._scenarios.change_many(dict.fromkeys(scenario_ids, count))
        except StoreFailed as error:
            _note_all_unsaved(scenario_ids, error)
            return
        await self._follow_up((), _list_retried(saved), trigger)

    def count_ready(self) -> int:
        return len(self._find_ready())

    def _find_ready(self) -> tuple[StoredScenario, ...]:
        scenarios, tasks = self._scenarios.stored, self._tasks()
        landed = list_landed_tasks(tasks)
        return find_ready_scenarios(scenarios, landed, list_removed_needs(scenarios, tasks))

    async def hear(self, result: SetResult) -> None:
        """Act on a ``scenarios`` run's verdicts for the versions it fired, recording their results
        and counting the runs that gave none in one save; when that save fails, none of them is
        recorded, and each of their scenarios is counted as unsaved in a second."""
        if result.check_set.name != SCENARIO_SET:
            return
        heard = take_heard_fire(self._fired, result.check_set.steps)
        self._fired = heard.held
        steps = read_scenario_steps(result.verdicts, result.unprepared)
        confirming = self._let_go_confirmations(steps, heard.held)
        _note_unrun(result)
        outputs = read_scenario_outputs(result.failures)
        decided = [
            self._hear_step(step, outputs.get(step.scenario_id))
            for step in _list_heard_steps(steps, heard.versions, confirming, self._asked)
        ]
        saved = await self._record(decided)
        recorded = _keep_all_recorded(decided, saved)
        self._asked = drop_asked_versions(self._asked, recorded.keys())
        acted = _list_acted(decided, recorded)
        await self._save_outputs({found.scenario_id: found.last_run for found in acted})
        followed = [found.followed for found in acted]
        await self._follow_up(followed, _list_retried(saved), result.trigger)

    def _let_go_confirmations(
        self, steps: Sequence[tuple[int, RunVerdict]], held: tuple[FiredRun, ...]
    ) -> Confirmations:
        confirming = self._confirming
        self._confirming = hold_confirmations(
            confirming, {scenario_id for scenario_id, _ in steps}, {}, held
        )
        return confirming

    def _hear_step(self, step: _HeardStep, output: str | None) -> _Decided:
        stored = self._scenarios.find(step.scenario_id)
        if stored is None:
            _note_gone(step)
            return None
        next_step = decide_run(stored, step.verdict, step.confirming)
        if isinstance(next_step, Record):
            return _ToRecord(step, next_step.result, output)
        reason = find_unrecorded_reason(stored, step.snapshot, step.verdict, next_step)
        acted = _act_unrecorded(step, next_step, stored, output)
        return None if reason is None else _ToCount(step.scenario_id, reason, acted)

    async def _follow_up(
        self, followed: Sequence[_Followed], retried: Sequence[StoredScenario], trigger: str
    ) -> None:
        for found in _list_to_repair(followed):
            await self._repair(found.stored)
        to_confirm = _list_to_confirm(followed)
        asked = {found.stored.id: found.snapshot for found in to_confirm}
        asked_again = ask_retried_versions(self._asked, retried)
        self._asked = ask_versions(self._asked, asked)
        ready = _list_rerun(to_confirm, retried)
        if ready:
            self._start_run(ready, trigger, {**asked_again, **asked})
        confirmed = _list_confirmed(followed)
        if confirmed:
            await self._confirmed(confirmed)

    async def _record(
        self, decided: Sequence[_Decided]
    ) -> Mapping[int, StoredScenario | ScenarioRefused]:
        """The state each scenario ``decided`` names is left in once its result is recorded or
        its run counted, in one save, or why it isn't; none when the save fails, each then
        counted as unsaved instead."""
        at = self._clock()
        transitions = _list_transitions(decided, at)
        if not transitions:
            return {}
        try:
            return await self._scenarios.change_many(transitions)
        except StoreFailed:
            await self._count_unsaved(transitions.keys(), at)
            return {}

    async def _count_unsaved(self, scenario_ids: Collection[int], at: datetime) -> None:
        count = _count_as(UNSAVED_RUN, at)
        try:
            await self._scenarios.change_many(dict.fromkeys(scenario_ids, count))
        except StoreFailed as error:
            _note_all_unsaved(scenario_ids, error)

    async def _save_outputs(self, outputs: Mapping[int, LastRun | None]) -> None:
        try:
            await self._scenarios.save_outputs(outputs)
        except StoreFailed as error:
            _note_all_unsaved(outputs, error)


@dataclass(frozen=True)
class _ToConfirm:
    stored: StoredScenario
    snapshot: ScenarioVersion


@dataclass(frozen=True)
class _ToRepair:
    stored: StoredScenario


@dataclass(frozen=True)
class _Confirmed:
    scenario_id: int


type _Followed = _ToConfirm | _ToRepair | _Confirmed | None


@dataclass(frozen=True)
class _ToRecord:
    """A scenario's step whose run's ``result`` is to be recorded, with its ``output``."""

    step: _HeardStep
    result: ScenarioRunResult
    output: str | None


@dataclass(frozen=True)
class _Acted:
    """A scenario a run's step was acted on for: its id, the ``last_run`` to save for it, and
    what ``followed`` once the run's outputs are saved."""

    scenario_id: int
    last_run: LastRun | None
    followed: _Followed


@dataclass(frozen=True)
class _ToCount:
    """A scenario a run's step gave no result for, to count for ``reason``, and what's ``acted``
    on for it, if anything is."""

    scenario_id: int
    reason: UnrecordedRunReason
    acted: _Acted | None


type _Decided = _ToRecord | _ToCount | None


def _act_unrecorded(
    step: _HeardStep, next_step: RunNext, stored: StoredScenario, output: str | None
) -> _Acted | None:
    if not isinstance(next_step, Confirm | Repair):
        return None
    if not is_same_state(step.snapshot, stored):
        note_unrecorded(step.scenario_id, CHANGED_VERSION)
        return None
    last_run = _keep_last_run(output, step.snapshot)
    return _Acted(step.scenario_id, last_run, _follow(next_step, stored, step.snapshot))


def _keep_recorded(
    found: _ToRecord, outcome: StoredScenario | ScenarioRefused | None
) -> StoredScenario | None:
    scenario_id = found.step.scenario_id
    if outcome is None:
        return None
    if isinstance(outcome, ScenarioRefused):
        note_unrecorded(scenario_id, UNKNOWN_SCENARIO)
        return None
    if not is_same_state(found.step.snapshot, outcome):
        note_unrecorded(scenario_id, CHANGED_VERSION)
        return None
    return outcome


def _list_transitions(
    decided: Sequence[_Decided], at: datetime
) -> dict[int, ScenarioTransition[ScenarioRefused]]:
    return dict(_build_transition(found, at) for found in decided if found is not None)


def _build_transition(
    found: _ToRecord | _ToCount, at: datetime
) -> tuple[int, ScenarioTransition[ScenarioRefused]]:
    match found:
        case _ToRecord(step=step, result=result):
            return step.scenario_id, _record_as(step.snapshot, result, at)
        case _ToCount(scenario_id=scenario_id, reason=reason):
            return scenario_id, _count_as(reason, at)
        case unexpected:
            assert_never(unexpected)


def _note_all_unsaved(scenario_ids: Iterable[int], error: StoreFailed) -> None:
    for scenario_id in scenario_ids:
        note_unsaved(scenario_id, error)


def _keep_all_recorded(
    decided: Sequence[_Decided], saved: Mapping[int, StoredScenario | ScenarioRefused]
) -> dict[int, StoredScenario]:
    """The state of each scenario whose result ``decided`` recorded, as ``saved`` holds it; none
    when the save failed, which leaves ``saved`` empty."""
    return {
        found.step.scenario_id: stored
        for found in decided
        if isinstance(found, _ToRecord)
        and (stored := _keep_recorded(found, saved.get(found.step.scenario_id))) is not None
    }


def _list_acted(
    decided: Sequence[_Decided], recorded: Mapping[int, StoredScenario]
) -> list[_Acted]:
    acted = (_act_on(found, recorded) for found in decided)
    return [found for found in acted if found is not None]


def _act_on(found: _Decided, recorded: Mapping[int, StoredScenario]) -> _Acted | None:
    match found:
        case _ToRecord():
            return _act_on_recorded(found, recorded.get(found.step.scenario_id))
        case _ToCount(acted=acted):
            return acted
        case None:
            return None
        case unexpected:
            assert_never(unexpected)


def _act_on_recorded(found: _ToRecord, recorded: StoredScenario | None) -> _Acted | None:
    if recorded is None:
        return None
    step = found.step
    kept = read_recorded_run(found.result, found.output, step.confirming)
    if kept.steadiness == "flaky":
        note_flaky(step.scenario_id)
    confirmed = is_confirmed_failure(recorded, found.result)
    followed = _Confirmed(step.scenario_id) if confirmed else None
    return _Acted(step.scenario_id, _keep_last_run(kept.output, step.snapshot), followed)


def _keep_last_run(output: str | None, snapshot: ScenarioVersion) -> LastRun | None:
    return None if output is None else LastRun(output, snapshot.seed)


def _follow(
    next_step: Confirm | Repair, stored: StoredScenario, snapshot: ScenarioVersion
) -> _Followed:
    match next_step:
        case Confirm():
            return _ToConfirm(stored, snapshot)
        case Repair():
            return _ToRepair(stored)
        case unexpected:
            assert_never(unexpected)


def _list_to_repair(followed: Sequence[_Followed]) -> list[_ToRepair]:
    return [found for found in followed if isinstance(found, _ToRepair)]


def _list_to_confirm(followed: Sequence[_Followed]) -> list[_ToConfirm]:
    return [found for found in followed if isinstance(found, _ToConfirm)]


def _list_retried(saved: Mapping[int, StoredScenario | ScenarioRefused]) -> list[StoredScenario]:
    return [
        stored
        for stored in saved.values()
        if isinstance(stored, StoredScenario) and is_retried_run(stored)
    ]


def _list_rerun(
    to_confirm: Sequence[_ToConfirm], retried: Sequence[StoredScenario]
) -> tuple[StoredScenario, ...]:
    confirming = (found.stored for found in to_confirm)
    return tuple({stored.id: stored for stored in (*confirming, *retried)}.values())


def _list_confirmed(followed: Sequence[_Followed]) -> list[int]:
    return [found.scenario_id for found in followed if isinstance(found, _Confirmed)]


def _find_snapshot(
    versions: Mapping[str, ScenarioVersion], scenario_id: int, verdict: RunVerdict
) -> ScenarioVersion | None:
    snapshot = versions.get(name_scenario(scenario_id))
    if snapshot is None and is_run_result(verdict):
        note_unrecorded(scenario_id, UNFIRED_VERSION)
    return snapshot


def _list_heard_steps(
    steps: Sequence[tuple[int, RunVerdict]],
    versions: Mapping[str, ScenarioVersion],
    confirming: Confirmations,
    asked: AskedVersions,
) -> list[_HeardStep]:
    return [
        _HeardStep(
            scenario_id, verdict, snapshot, is_confirming(confirming, asked, scenario_id, snapshot)
        )
        for scenario_id, verdict in steps
        if (snapshot := _find_snapshot(versions, scenario_id, verdict)) is not None
    ]


def _note_gone(step: _HeardStep) -> None:
    if is_run_result(step.verdict):
        note_unrecorded(step.scenario_id, UNKNOWN_SCENARIO)
    return None


def _note_unrun(result: SetResult) -> None:
    for scenario_id, verdict in list_unrun_scenarios(result.verdicts, result.unprepared):
        current_span().event(
            SpanEventName.SCENARIO_UNRUN,
            {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_VERDICT: verdict},
        )
