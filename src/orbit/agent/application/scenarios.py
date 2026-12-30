import asyncio
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence

from orbit.agent.application.ports import Publish, ReadFailed, SessionStore
from orbit.agent.domain.scenario_tools import refuse_live_scenario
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
from orbit.execution import ignore_change
from orbit.protocol import INTERNAL, ErrorOccurred, ScenarioChanged, TaskState
from orbit.tracing import current_span

type ScenarioTransition[R] = Callable[[StoredScenario], StoredScenario | R]
type ScenarioWrite = Callable[[StoredScenario], Awaitable[bool]]
type HearChanged = Callable[[StoredScenario], None]
"""Hears each scenario's state as a change saved leaves it."""


class Scenarios:
    """The state of the open session's hidden scenarios, kept in ``store`` with their files and
    command, which are read from it only when wanted, and each change published with
    ``publish`` and told to :attr:`changed`, or to :attr:`changed_together` when changed with
    others by :meth:`change_many`, each ignoring it until set. Adds and changes are made one at
    a time; a failed save raises :class:`StoreFailed`, leaving the scenarios and frontends as
    they were."""

    def __init__(self, store: SessionStore, publish: Publish) -> None:
        self._store = store
        self._publish = publish
        self.changed: HearChanged = ignore_change
        self.changed_together: HearChanged = ignore_change
        self._session_id: str | None = None
        self._scenarios: tuple[StoredScenario, ...] = ()
        self._by_id: Mapping[int, StoredScenario] = {}
        self._changing = asyncio.Lock()

    @property
    def snapshot(self) -> tuple[ScenarioChanged, ...]:
        return tuple(describe_scenario(stored) for stored in self._scenarios)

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
                await self._publish(describe_scenario(stored))

    async def _take_on(self, session_id: str) -> None:
        listed = await self._list(session_id)
        self._session_id = session_id
        self._hold(() if isinstance(listed, ReadFailed) else listed)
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
        return tuple(describe_scenario(stored) for stored in kept)

    async def add(self, scenario: Scenario) -> StoredScenario | ScenarioRefused:
        """Store ``scenario`` and take it on, refused when the session keeps as many live
        scenarios as it may."""
        async with self._changing:
            refusal = refuse_live_scenario(self._scenarios)
            if refusal is not None:
                return refusal
            scenario_id = await self._store.add_scenario(scenario)
            stored = StoredScenario(scenario_id, scenario)
            self._hold((*self._scenarios, stored))
            await self._publish(describe_scenario(stored))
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
            changed = _list_changed(outcomes.values(), self._by_id)
            written = await self._store.update_scenarios(changed) if changed else frozenset()
            await self._hold_saved(_list_saved(changed, written))
            return _refuse_unwritten(outcomes, changed, written)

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
            await self._publish(describe_scenario(stored))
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
        self, scenario_id: int, written: ScenarioFiles
    ) -> StoredScenario | ScenarioRefused:
        """Save ``written`` as the scenario ``scenario_id``'s files and command, with the state
        that saving them gives it, in one write."""

        def save(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
            return save_scenario_files(stored, written)

        async def write(changed: StoredScenario) -> bool:
            return await self._store.save_scenario_files(changed, written)

        return await self._change(scenario_id, save, write)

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
            if not isinstance(changed, StoredScenario) or changed == self.find(scenario_id):
                return changed
            return await self._save(changed, write)

    async def _save(
        self, changed: StoredScenario, write: ScenarioWrite
    ) -> StoredScenario | ScenarioRefused:
        if not await write(changed):
            return _refuse_unknown(changed.id)
        self._hold(_replace_held(self._scenarios, (changed,)))
        await self._publish(describe_scenario(changed))
        self.changed(changed)
        return changed

    def _hold(self, scenarios: tuple[StoredScenario, ...]) -> None:
        self._scenarios = scenarios
        self._by_id = {stored.id: stored for stored in scenarios}

    async def _list(self, session_id: str) -> tuple[StoredScenario, ...] | ReadFailed:
        try:
            return await self._store.list_scenarios(session_id)
        except ReadFailed as error:
            current_span().error(word_unread_scenarios(str(error)), error)
            return error


def _list_changed(
    outcomes: Iterable[object], held: Mapping[int, StoredScenario]
) -> list[StoredScenario]:
    return [
        outcome
        for outcome in outcomes
        if isinstance(outcome, StoredScenario) and outcome != held.get(outcome.id)
    ]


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
    by_id = {stored.id: stored for stored in changed}
    return tuple(by_id.get(stored.id, stored) for stored in held)


def _refuse_unknown(scenario_id: int) -> ScenarioRefused:
    return ScenarioRefused(word_unknown_scenario(scenario_id))
