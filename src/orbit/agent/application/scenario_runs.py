from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import assert_never

from orbit.agent.application.ports import (
    DrawSeed,
    HiddenFilesUnread,
    ReadFailed,
    StoreFailed,
)
from orbit.agent.application.scenarios import Scenarios, ScenarioTransition
from orbit.agent.application.set_runs import SetResult, SetRuns
from orbit.agent.domain.scenario_runs import (
    CHANGED_VERSION,
    UNFIRED_VERSION,
    UNKNOWN_SCENARIO,
    Confirm,
    Confirmations,
    FiredRun,
    Ignore,
    Record,
    Repair,
    ScenarioUnrecorded,
    ScenarioVerdict,
    ScenarioVersion,
    UnfinishedRuns,
    UnfinishedVerdict,
    UnrecordedReason,
    add_fire,
    ask_confirmations,
    ask_due_confirmations,
    build_scenario_set,
    can_run_scenario,
    capture_versions,
    choose_seeds,
    decide_run,
    drop_unfinished_runs,
    find_ready_scenarios,
    find_running_scenarios,
    find_step_version,
    find_unfinished_runs,
    hold_confirmations,
    is_confirmed_failure,
    is_confirming,
    is_run_result,
    is_same_state,
    is_same_version,
    list_landed_tasks,
    list_removed_needs,
    list_seed_variables,
    list_unrun_scenarios,
    merge_due_fire,
    note_unfinished_run,
    read_recorded_run,
    read_scenario_outputs,
    read_scenario_steps,
    record_scenario_version,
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
)
from orbit.agent.domain.verification import SCENARIO_SET, VerificationStep
from orbit.execution.crew import Crew
from orbit.protocol import TaskState
from orbit.protocol.scenarios import name_scenario, parse_scenario_name
from orbit.tracing import AttributeKey, SpanEventName, current_span


def _record_as(
    snapshot: ScenarioVersion, result: ScenarioRunResult
) -> ScenarioTransition[ScenarioUnrecorded]:
    def record(stored: StoredScenario) -> StoredScenario | ScenarioUnrecorded:
        return record_scenario_version(stored, snapshot, result)

    return record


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
    verdict: ScenarioVerdict
    snapshot: ScenarioVersion
    confirming: bool


@dataclass(frozen=True)
class ScenarioRunParts:
    """What :class:`ScenarioRuns` works with: the ``scenarios``, the ``tasks`` on the board, the
    set runs ``sets`` gives, if any, ``repair`` and ``confirmed`` to hear what follows a run, and
    ``draw_seed`` for each step's fresh seed."""

    scenarios: Scenarios
    tasks: Callable[[], Sequence[TaskState]]
    sets: Callable[[], SetRuns | None]
    repair: RepairScenario
    confirmed: HearConfirmed
    draw_seed: DrawSeed


class ScenarioRuns:
    """Orbit's own ``scenarios`` set, made from the ready ones of ``scenarios``, whose needs land as
    the tasks ``tasks`` gives say, and run by the set runs ``sets`` gives, if any, each step given a
    fresh seed from ``draw_seed``. Their commands are read from the store in the background, which
    :meth:`close` stops. Each run fired is held with its scenarios' versions until it is heard, or
    until a later one fires while no run is going with it, so a step runs, and a verdict counts,
    only for the version its run fired; a fire takes on the steps it lacks of a run still due, which
    it replaces. A scenario's first failure is run once more, with any others to confirm and those
    of a run due, before it counts; those to confirm are held by id, with the version asked for and
    the run fired for them, until a run of theirs is heard, and let go when that run never fires or
    is replaced or cancelled, but a fire taking on their run due asks for them again; a
    confirmation's step is given the seed of the run it confirms. One whose step itself couldn't
    start goes to ``repair``, if approved and still runnable, and ``confirmed`` hears the approved
    ones whose failure is confirmed. One whose step came out killed or unprepared is
    :attr:`unfinished` until its run fires again or it changes."""

    def __init__(self, parts: ScenarioRunParts) -> None:
        self._scenarios = parts.scenarios
        self._tasks = parts.tasks
        self._sets = parts.sets
        self._repair = parts.repair
        self._confirmed = parts.confirmed
        self._draw_seed = parts.draw_seed
        self._loading = Crew()
        self._fired: tuple[FiredRun, ...] = ()
        self._confirming: Confirmations = {}
        self._reading: tuple[frozenset[int], ...] = ()
        self._unfinished: UnfinishedRuns = {}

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

    @property
    def unfinished(self) -> Mapping[int, UnfinishedVerdict]:
        """How the last run heard of each scenario came out, by id, for those whose step was
        killed or unprepared, not fired again since, and still the status and version they were
        when it was."""
        return find_unfinished_runs(self._unfinished, self._scenarios.stored)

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
        if sets is None or not commands:
            return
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
        self._unfinished = drop_unfinished_runs(
            self._unfinished, [command.stored.id for command in commands]
        )
        self._confirming = hold_confirmations(
            self._confirming, (), ask_confirmations(confirms, fired), self._fired
        )
        sets.use_sets((replace(built, steps=fired.steps),))
        sets.run(SCENARIO_SET, trigger)

    async def _read_commands(self, ready: Sequence[StoredScenario]) -> tuple[ScenarioCommand, ...]:
        try:
            commands = await self._scenarios.read_commands([stored.id for stored in ready])
        except ReadFailed as error:
            current_span().event(
                SpanEventName.SCENARIO_UNREAD,
                {AttributeKey.SCENARIO_COUNT: len(ready), AttributeKey.ERROR_MESSAGE: str(error)},
            )
            return ()
        return tuple(command for command in commands if can_run_scenario(command.stored))

    def count_ready(self) -> int:
        return len(self._find_ready())

    def _find_ready(self) -> tuple[StoredScenario, ...]:
        scenarios, tasks = self._scenarios.stored, self._tasks()
        landed = list_landed_tasks(tasks)
        return find_ready_scenarios(scenarios, landed, list_removed_needs(scenarios, tasks))

    async def hear(self, result: SetResult) -> None:
        """Act on what each scenario of a ``scenarios`` run came out as, if it is still the
        version that run fired: record a pass, or a failure a second run confirmed, firing that
        second run for a first failure, and save the run's outputs in one call, each failed or
        unstarted step's and none for a pass; then send an approved scenario whose step itself
        couldn't start to its writer. A scenario no step may run now is left as it is. A step
        killed, unstarted or unprepared by orbit is noted on the span, a scenario changed since
        is noted unrecorded, and one whose save fails is skipped."""
        if result.check_set.name != SCENARIO_SET:
            return
        heard = take_heard_fire(self._fired, result.check_set.steps)
        self._fired = heard.held
        steps = read_scenario_steps(result.verdicts, result.unprepared)
        confirming = self._let_go_confirmations(steps, heard.held)
        _note_unrun(result)
        outputs = read_scenario_outputs(result.failures)
        acted = [
            found
            for step in _list_heard_steps(steps, heard.versions, confirming)
            if (found := await self._hear_step(step, outputs.get(step.scenario_id))) is not None
        ]
        await self._save_outputs({found.scenario_id: found.last_run for found in acted})
        await self._follow_up([found.followed for found in acted], result.trigger)

    def _let_go_confirmations(
        self, steps: Sequence[tuple[int, ScenarioVerdict]], held: tuple[FiredRun, ...]
    ) -> Confirmations:
        confirming = self._confirming
        self._confirming = hold_confirmations(
            confirming, {scenario_id for scenario_id, _ in steps}, {}, held
        )
        return confirming

    async def _hear_step(self, step: _HeardStep, output: str | None) -> _Acted | None:
        stored = self._scenarios.find(step.scenario_id)
        if stored is None:
            _note_gone(step)
            return None
        self._unfinished = note_unfinished_run(
            self._unfinished, stored, step.verdict, step.snapshot
        )
        next_step = decide_run(stored, step.verdict, step.confirming)
        if isinstance(next_step, Record):
            return await self._record_run(step, next_step.result, output)
        if isinstance(next_step, Ignore):
            return None
        if not is_same_state(step.snapshot, stored):
            _note_unrecorded(step.scenario_id, CHANGED_VERSION)
            return None
        last_run = _keep_last_run(output, step.snapshot)
        return _Acted(step.scenario_id, last_run, _follow(next_step, stored, step.snapshot))

    async def _record_run(
        self, step: _HeardStep, result: ScenarioRunResult, output: str | None
    ) -> _Acted | None:
        recorded = await self._record(step.scenario_id, step.snapshot, result)
        if recorded is None:
            return None
        kept = read_recorded_run(result, output, step.confirming)
        if kept.steadiness == "flaky":
            _note_flaky(step.scenario_id)
        confirmed = is_confirmed_failure(recorded, result)
        followed = _Confirmed(step.scenario_id) if confirmed else None
        return _Acted(step.scenario_id, _keep_last_run(kept.output, step.snapshot), followed)

    async def _follow_up(self, followed: Sequence[_Followed], trigger: str) -> None:
        for found in _list_to_repair(followed):
            await self._repair(found.stored)
        to_confirm = _list_to_confirm(followed)
        if to_confirm:
            asked = {found.stored.id: found.snapshot for found in to_confirm}
            ready = [found.stored for found in to_confirm]
            self._start_run(ready, trigger, asked)
        confirmed = _list_confirmed(followed)
        if confirmed:
            await self._confirmed(confirmed)

    async def _record(
        self, scenario_id: int, snapshot: ScenarioVersion, result: ScenarioRunResult
    ) -> StoredScenario | None:
        try:
            changed = await self._scenarios.change(scenario_id, _record_as(snapshot, result))
        except StoreFailed as error:
            _note_unsaved(scenario_id, error)
            return None
        if isinstance(changed, StoredScenario):
            return changed
        reason = UNKNOWN_SCENARIO if isinstance(changed, ScenarioRefused) else changed.reason
        _note_unrecorded(scenario_id, reason)
        return None

    async def _save_outputs(self, outputs: Mapping[int, LastRun | None]) -> None:
        try:
            await self._scenarios.save_outputs(outputs)
        except StoreFailed as error:
            for scenario_id in outputs:
                _note_unsaved(scenario_id, error)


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
class _Acted:
    """A scenario a run's step was acted on for: its id, the ``last_run`` to save for it, and
    what ``followed`` once the run's outputs are saved."""

    scenario_id: int
    last_run: LastRun | None
    followed: _Followed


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


def _list_confirmed(followed: Sequence[_Followed]) -> list[int]:
    return [found.scenario_id for found in followed if isinstance(found, _Confirmed)]


def _find_snapshot(
    versions: Mapping[str, ScenarioVersion], scenario_id: int, verdict: ScenarioVerdict
) -> ScenarioVersion | None:
    snapshot = versions.get(name_scenario(scenario_id))
    if snapshot is None and is_run_result(verdict):
        _note_unrecorded(scenario_id, UNFIRED_VERSION)
    return snapshot


def _list_heard_steps(
    steps: Sequence[tuple[int, ScenarioVerdict]],
    versions: Mapping[str, ScenarioVersion],
    confirming: Confirmations,
) -> list[_HeardStep]:
    return [
        _HeardStep(scenario_id, verdict, snapshot, is_confirming(confirming, scenario_id, snapshot))
        for scenario_id, verdict in steps
        if (snapshot := _find_snapshot(versions, scenario_id, verdict)) is not None
    ]


def _note_gone(step: _HeardStep) -> None:
    if is_run_result(step.verdict):
        _note_unrecorded(step.scenario_id, UNKNOWN_SCENARIO)
    return None


def _note_unrun(result: SetResult) -> None:
    for scenario_id, verdict in list_unrun_scenarios(result.verdicts, result.unprepared):
        current_span().event(
            SpanEventName.SCENARIO_UNRUN,
            {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_VERDICT: verdict},
        )


def _note_flaky(scenario_id: int) -> None:
    current_span().event(SpanEventName.SCENARIO_FLAKY, {AttributeKey.SCENARIO_ID: scenario_id})


def _note_unsaved(scenario_id: int, error: StoreFailed) -> None:
    current_span().event(
        SpanEventName.SCENARIO_UNSAVED,
        {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.ERROR_MESSAGE: str(error)},
    )


def _note_unrecorded(scenario_id: int, reason: UnrecordedReason) -> None:
    current_span().event(
        SpanEventName.SCENARIO_UNRECORDED,
        {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_REASON: reason},
    )
