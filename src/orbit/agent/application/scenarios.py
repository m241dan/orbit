import asyncio
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from itertools import groupby
from operator import itemgetter

from orbit.agent.application.ports import Publish, ReadFailed, SessionStore
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.scenario_history import (
    ScenarioStep,
    build_proposed_step,
    drop_steps,
    list_taken_steps,
    show_scenario,
    take_step,
)
from orbit.agent.domain.scenario_runs import find_blocking_need
from orbit.agent.domain.scenario_tools import refuse_live_scenario, word_scenario_unloaded
from orbit.agent.domain.scenario_writing import decide_undecided_lines, find_unmarked_lines
from orbit.agent.domain.scenarios import (
    LastRun,
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioFiles,
    ScenarioRefused,
    StoredScenario,
    describe_scenario,
    mark_listed,
    save_scenario_files,
    word_unknown_scenario,
    word_unread_scenarios,
)
from orbit.agent.domain.verification import MAX_FALLBACK_FIXES
from orbit.execution import ignore_change
from orbit.protocol import (
    INTERNAL,
    INVALID,
    ErrorOccurred,
    Event,
    ScenarioChanged,
    ScenarioShown,
    ShowScenario,
    TaskChanged,
    TaskListChanged,
    TaskState,
)
from orbit.tracing import current_span

type ScenarioTransition[R] = Callable[[StoredScenario], StoredScenario | R]
"""Changes a scenario's state, or says why not; a :class:`ChangedScenario` it returns carries
the steps of its history the change takes."""
type ScenarioWrite = Callable[[StoredScenario], Awaitable[bool]]
type HearChanged = Callable[[StoredScenario], None]
"""Hears each scenario's state as a change saved leaves it."""
type FindTask = Callable[[str], TaskState | None]
"""The open session's task of an id, as its board holds it, none when it holds none."""
type ReadFixLimit = Callable[[], int]
"""The fixes a scenario may take, as verification has it now."""


def find_no_task(task_id: str) -> TaskState | None:
    return None


def read_default_fix_limit() -> int:
    return MAX_FALLBACK_FIXES


class Scenarios:
    """The state of the open session's hidden scenarios, kept in ``store`` with their files and
    command, which are read from it only when wanted, and each change published with
    ``publish`` and told to :attr:`changed`, or to :attr:`changed_together` when changed with
    others by :meth:`change_many`, each ignoring it until set. Each is published with the need
    it's blocked by, worked out from the board :attr:`find_task` looks tasks up on, which finds
    none until set, and published again when a change to the tasks changes that need, with the
    fixes each may take as :attr:`fix_limit` reads them, the default until set. Each add and
    change saves the steps of the scenario's history it takes in the same write, a change
    taking steps but leaving the state as it was saving them alone, publishing nothing. Adds and
    changes are made one at a time; a failed save raises :class:`StoreFailed`, leaving the
    scenarios, their histories and frontends as they were."""

    def __init__(self, store: SessionStore, publish: Publish) -> None:
        self._store = store
        self._publish = publish
        self.changed: HearChanged = ignore_change
        self.changed_together: HearChanged = ignore_change
        self.find_task: FindTask = find_no_task
        self.fix_limit: ReadFixLimit = read_default_fix_limit
        self._session_id: str | None = None
        self._scenarios: tuple[StoredScenario, ...] = ()
        self._by_id: Mapping[int, StoredScenario] = {}
        self._by_need: Mapping[str, tuple[int, ...]] = {}
        self._blocked: dict[int, str | None] = {}
        self._changing = asyncio.Lock()

    @property
    def snapshot(self) -> tuple[ScenarioChanged, ...]:
        fix_limit = self.fix_limit()
        return tuple(
            describe_scenario(stored, self._find_blocking_need(stored), fix_limit)
            for stored in self._scenarios
        )

    @property
    def stored(self) -> tuple[StoredScenario, ...]:
        return self._scenarios

    def find(self, scenario_id: int) -> StoredScenario | None:
        """The state of the open session's scenario ``scenario_id`` as held, if it has one."""
        return self._by_id.get(scenario_id)

    async def load(self, scenario_id: int) -> LoadedScenario | None:
        """The open session's scenario ``scenario_id`` with its files and command, read from the
        store, if it has one. Raises :class:`ReadFailed` when it can't be read."""
        if self.find(scenario_id) is None:
            return None
        return await self._store.load_scenario(scenario_id)

    async def read_commands(self, scenario_ids: Collection[int]) -> tuple[ScenarioCommand, ...]:
        """The state and command of each of the open session's scenarios ``scenario_ids`` that
        it has, read from the store in one read, without their files. Raises
        :class:`ReadFailed` when they can't be read."""
        held = [scenario_id for scenario_id in scenario_ids if self.find(scenario_id) is not None]
        return await self._store.read_scenario_commands(held) if held else ()

    async def open(self, session_id: str) -> None:
        """Take on the scenarios of the session ``session_id``: none, with an error published,
        when they can't be read."""
        async with self._changing:
            await self._take_on(session_id)

    async def reopen(self, session_id: str) -> None:
        """Take on the scenarios of the session ``session_id`` as :meth:`open` does, then publish
        each one held, for the frontends whose snapshot came before the read."""
        async with self._changing:
            await self._take_on(session_id)
            for stored in self._scenarios:
                await self._publish(self._describe(stored))

    async def hear_tasks(self, event: Event) -> None:
        """Publish again each held scenario needing a task ``event`` changes or removes whose
        blocking need that changes, and none other; nothing is saved."""
        affected = dict.fromkeys(
            scenario_id
            for task_id in _list_changed_task_ids(event)
            for scenario_id in self._by_need.get(task_id, ())
        )
        for scenario_id in affected:
            stored = self._by_id[scenario_id]
            if self._find_blocking_need(stored) != self._blocked.get(scenario_id):
                await self._publish(self._describe(stored))

    def _describe(self, stored: StoredScenario) -> ScenarioChanged:
        blocked_by = self._find_blocking_need(stored)
        self._blocked[stored.id] = blocked_by
        return describe_scenario(stored, blocked_by, self.fix_limit())

    def _find_blocking_need(self, stored: StoredScenario) -> str | None:
        tasks = {
            need: state
            for need in stored.scenario.needs
            if (state := self.find_task(need)) is not None
        }
        return find_blocking_need(stored, tasks)

    async def _take_on(self, session_id: str) -> None:
        listed = await self._list(session_id)
        self._session_id = session_id
        self._hold(() if isinstance(listed, ReadFailed) else listed)
        self._blocked = {stored.id: self._find_blocking_need(stored) for stored in self._scenarios}
        if isinstance(listed, ReadFailed):
            message = word_unread_scenarios(str(listed))
            await self._publish(ErrorOccurred(code=INTERNAL, message=message))

    async def read(self, session_id: str) -> tuple[ScenarioChanged, ...]:
        """The scenarios of the session ``session_id``: the open one's as held, another's read
        from the store, none when they can't be read."""
        if session_id == self._session_id:
            return self.snapshot
        listed = await self._list(session_id)
        kept = () if isinstance(listed, ReadFailed) else listed
        fix_limit = self.fix_limit()
        return tuple(describe_scenario(stored, None, fix_limit) for stored in kept)

    async def show(self, session_id: str, command: ShowScenario) -> ScenarioShown:
        """The scenario ``command`` names of the session ``session_id`` as ``ShowScenario`` shows
        it, its test read from the store only when ``command`` asks for it. Raises
        :class:`Refused` as ``invalid`` when the session hasn't that scenario, and as
        ``internal`` when the store can't read it."""
        scenario_id = command.scenario_id
        try:
            shown = await self._read_shown(session_id, command)
        except ReadFailed as error:
            raise Refused(INTERNAL, word_scenario_unloaded(scenario_id, str(error))) from error
        if shown is None:
            raise Refused(INVALID, word_unknown_scenario(scenario_id))
        return shown

    async def _read_shown(self, session_id: str, command: ShowScenario) -> ScenarioShown | None:
        scenario_id = command.scenario_id
        stored = await self._find_in(session_id, scenario_id)
        if stored is None:
            return None
        history = await self._store.list_scenario_steps(session_id, scenario_id)
        if not command.test:
            return show_scenario(stored, history, None)
        loaded = await self._store.load_scenario(scenario_id)
        return None if loaded is None else show_scenario(stored, history, loaded)

    async def _find_in(self, session_id: str, scenario_id: int) -> StoredScenario | None:
        if session_id == self._session_id:
            return self.find(scenario_id)
        listed = await self._store.list_scenarios(session_id)
        return next((stored for stored in listed if stored.id == scenario_id), None)

    async def add(self, scenario: Scenario) -> StoredScenario | ScenarioRefused:
        """Store ``scenario`` and take it on, refused when the session keeps as many live
        scenarios as it may."""
        async with self._changing:
            refusal = refuse_live_scenario(self._scenarios)
            if refusal is not None:
                return refusal
            scenario_id = await self._store.add_scenario(scenario, (build_proposed_step(scenario),))
            stored = StoredScenario(scenario_id, scenario)
            self._hold((*self._scenarios, stored))
            await self._publish(self._describe(stored))
            return stored

    async def change[R](
        self, scenario_id: int, transition: ScenarioTransition[R]
    ) -> StoredScenario | ScenarioRefused | R:
        """Change the state of the scenario ``scenario_id`` by ``transition``, leaving its files
        and command as they are."""
        return await self._change(scenario_id, transition, self._store.update_scenario)

    async def change_many[R](
        self, transitions: Mapping[int, ScenarioTransition[R]]
    ) -> dict[int, StoredScenario | ScenarioRefused | R]:
        """Change the state of each scenario ``transitions`` names by its transition, leaving
        their files and command as they are, saving those changed in one store call and telling
        each to :attr:`changed_together`. Raises :class:`StoreFailed` when they can't be saved,
        leaving every one of them as it was."""
        async with self._changing:
            outcomes = self._apply_all(transitions)
            to_write = _list_to_write(outcomes.values(), self._by_id)
            written = await self._store.update_scenarios(to_write) if to_write else frozenset()
            changed = _list_changed(to_write, self._by_id)
            await self._hold_saved(_list_saved(changed, written))
            return _refuse_unwritten(_keep_states(outcomes), to_write, written)

    def _apply_all[R](
        self, transitions: Mapping[int, ScenarioTransition[R]]
    ) -> dict[int, StoredScenario | ScenarioRefused | R]:
        return {
            scenario_id: self._apply(scenario_id, transition)
            for scenario_id, transition in transitions.items()
        }

    async def _hold_saved(self, saved: Sequence[StoredScenario]) -> None:
        self._hold(_replace_held(self._scenarios, saved))
        for stored in saved:
            await self._publish(self._describe(stored))
            self.changed_together(stored)

    def _apply[R](
        self, scenario_id: int, transition: ScenarioTransition[R]
    ) -> StoredScenario | ScenarioRefused | R:
        current = self.find(scenario_id)
        return _refuse_unknown(scenario_id) if current is None else transition(current)

    async def mark_listed(self, tasks: Sequence[TaskState]) -> None:
        """Mark each held scenario a writer's task of ``tasks`` lists as listed, saving those
        changed in one store call, so the mark outlives the task. Nothing frontends see changes,
        so nothing is published nor told. Raises :class:`StoreFailed` when they can't be saved,
        leaving them as they were."""
        async with self._changing:
            unmarked = find_unmarked_lines(self._scenarios, tasks)
            marked = [mark_listed(stored) for stored in unmarked]
            written = await self._store.update_scenarios(marked) if marked else frozenset()
            self._hold(_replace_held(self._scenarios, _list_saved(marked, written)))

    async def decide_listings(self, tasks: Sequence[TaskState], opening: Collection[str]) -> None:
        """Decide the listing of each held line approved before its listing was decided as it
        was approved, over ``tasks`` and the ``opening`` phase's tasks, saving those changed in
        one store call, so each is decided once. Nothing frontends see changes, so nothing is
        published nor told. Raises :class:`StoreFailed` when they can't be saved, leaving them
        as they were."""
        async with self._changing:
            decided = decide_undecided_lines(self._scenarios, tasks, opening)
            written = await self._store.update_scenarios(decided) if decided else frozenset()
            self._hold(_replace_held(self._scenarios, _list_saved(decided, written)))

    async def save_files(
        self, scenario_id: int, written: ScenarioFiles, step: ScenarioStep | None = None
    ) -> StoredScenario | ScenarioRefused:
        """Save ``written`` as the scenario ``scenario_id``'s files and command, with the state
        that saving them gives it and ``step``, if given, added to its history, in one write."""

        def save(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
            saved = save_scenario_files(stored, written)
            return saved if step is None else take_step(saved, step)

        async def write(changed: StoredScenario) -> bool:
            return await self._store.save_scenario_files(changed, written)

        return await self._change(scenario_id, save, write)

    async def add_steps(self, scenario_id: int, steps: Sequence[ScenarioStep]) -> None:
        """Add ``steps`` to the history of the held scenario ``scenario_id``, in one write that
        leaves its state as it is; nothing for one not held. Raises :class:`StoreFailed` when
        they can't be saved."""
        async with self._changing:
            if self.find(scenario_id) is not None:
                await self._store.add_scenario_steps(scenario_id, steps)

    async def save_outputs(self, outputs: Mapping[int, LastRun | None]) -> None:
        """Save each of ``outputs`` as the last output and seed of the held scenario it names,
        none clearing both, in one store call, leaving their state, files and command as they
        are. They are never published. Raises :class:`StoreFailed` when they can't be saved."""
        async with self._changing:
            held = {
                scenario_id: output
                for scenario_id, output in outputs.items()
                if self.find(scenario_id) is not None
            }
            if held:
                await self._store.save_scenario_outputs(held)

    async def _change[R](
        self, scenario_id: int, transition: ScenarioTransition[R], write: ScenarioWrite
    ) -> StoredScenario | ScenarioRefused | R:
        async with self._changing:
            changed = self._apply(scenario_id, transition)
            if not isinstance(changed, StoredScenario):
                return changed
            held = self.find(scenario_id)
            if not _is_to_write(changed, held):
                return drop_steps(changed)
            return await self._save(changed, held, write)

    async def _save(
        self, changed: StoredScenario, held: StoredScenario | None, write: ScenarioWrite
    ) -> StoredScenario | ScenarioRefused:
        if not await write(changed):
            return _refuse_unknown(changed.id)
        kept = drop_steps(changed)
        if kept == held:
            return kept
        self._hold(_replace_held(self._scenarios, (kept,)))
        await self._publish(self._describe(kept))
        self.changed(kept)
        return kept

    def _hold(self, scenarios: tuple[StoredScenario, ...]) -> None:
        self._scenarios = scenarios
        self._by_id = {stored.id: stored for stored in scenarios}
        self._by_need = _group_by_need(scenarios)

    async def _list(self, session_id: str) -> tuple[StoredScenario, ...] | ReadFailed:
        try:
            return await self._store.list_scenarios(session_id)
        except ReadFailed as error:
            current_span().error(word_unread_scenarios(str(error)), error)
            return error


def _list_changed_task_ids(event: Event) -> tuple[str, ...]:
    """The ids of the tasks ``event`` says changed or were removed, none for an event about
    anything else."""
    match event:
        case TaskChanged(task=task):
            return (task.id,)
        case TaskListChanged(changed=changed, removed=removed):
            return (*(state.id for state in changed), *removed)
    return ()


def _group_by_need(scenarios: Iterable[StoredScenario]) -> Mapping[str, tuple[int, ...]]:
    pairs = sorted((need, stored.id) for stored in scenarios for need in stored.scenario.needs)
    return {
        need: tuple(scenario_id for _, scenario_id in found)
        for need, found in groupby(pairs, key=itemgetter(0))
    }


def _is_to_write(changed: StoredScenario, held: StoredScenario | None) -> bool:
    """Whether ``changed`` is to be written over ``held``: its state differs, or its change
    takes steps of its history."""
    return drop_steps(changed) != held or bool(list_taken_steps(changed))


def _list_to_write(
    outcomes: Iterable[object], held: Mapping[int, StoredScenario]
) -> list[StoredScenario]:
    return [
        outcome
        for outcome in outcomes
        if isinstance(outcome, StoredScenario) and _is_to_write(outcome, held.get(outcome.id))
    ]


def _list_changed(
    to_write: Iterable[StoredScenario], held: Mapping[int, StoredScenario]
) -> list[StoredScenario]:
    kept = (drop_steps(changed) for changed in to_write)
    return [stored for stored in kept if stored != held.get(stored.id)]


def _keep_states[R](
    outcomes: Mapping[int, StoredScenario | ScenarioRefused | R],
) -> dict[int, StoredScenario | ScenarioRefused | R]:
    return {
        scenario_id: drop_steps(outcome) if isinstance(outcome, StoredScenario) else outcome
        for scenario_id, outcome in outcomes.items()
    }


def _list_saved(changed: Sequence[StoredScenario], written: frozenset[int]) -> list[StoredScenario]:
    return [stored for stored in changed if stored.id in written]


def _refuse_unwritten[R](
    outcomes: Mapping[int, StoredScenario | ScenarioRefused | R],
    changed: Sequence[StoredScenario],
    written: frozenset[int],
) -> dict[int, StoredScenario | ScenarioRefused | R]:
    refused = {stored.id for stored in changed} - written
    return {
        scenario_id: _refuse_unknown(scenario_id) if scenario_id in refused else outcome
        for scenario_id, outcome in outcomes.items()
    }


def _replace_held(
    held: tuple[StoredScenario, ...], changed: Iterable[StoredScenario]
) -> tuple[StoredScenario, ...]:
    by_id = {stored.id: drop_steps(stored) for stored in changed}
    return tuple(by_id.get(stored.id, stored) for stored in held)


def _refuse_unknown(scenario_id: int) -> ScenarioRefused:
    return ScenarioRefused(word_unknown_scenario(scenario_id))
