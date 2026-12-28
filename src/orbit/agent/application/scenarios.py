import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping

from orbit.agent.application.ports import Publish, ReadFailed, SessionStore
from orbit.agent.domain.scenario_tools import refuse_live_scenario
from orbit.agent.domain.scenarios import (
    LastRun,
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioFiles,
    ScenarioRefused,
    StoredScenario,
    describe_scenario,
    save_scenario_files,
    word_unknown_scenario,
    word_unread_scenarios,
)
from orbit.execution import ignore_change
from orbit.protocol import INTERNAL, ErrorOccurred, ScenarioChanged
from orbit.tracing import current_span

type ScenarioTransition[R] = Callable[[StoredScenario], StoredScenario | R]
type ScenarioWrite = Callable[[StoredScenario], Awaitable[bool]]
type HearChanged = Callable[[StoredScenario], None]
"""Hears each scenario's state as a change saved leaves it."""


class Scenarios:
    """The state of the open session's hidden scenarios, kept in ``store`` with their files and
    command, which are read from it only when wanted, and each change published with
    ``publish`` and told to :attr:`changed`, which ignores it until set. Adds and changes are
    made one at a time; a failed save raises :class:`StoreFailed`, leaving the scenarios and
    frontends as they were."""

    def __init__(self, store: SessionStore, publish: Publish) -> None:
        self._store = store
        self._publish = publish
        self.changed: HearChanged = ignore_change
        self._session_id: str | None = None
        self._scenarios: tuple[StoredScenario, ...] = ()
        self._changing = asyncio.Lock()

    @property
    def snapshot(self) -> tuple[ScenarioChanged, ...]:
        return tuple(describe_scenario(stored) for stored in self._scenarios)

    @property
    def stored(self) -> tuple[StoredScenario, ...]:
        return self._scenarios

    def find(self, scenario_id: int) -> StoredScenario | None:
        """The state of the open session's scenario ``scenario_id`` as held, if it has one."""
        return next((stored for stored in self._scenarios if stored.id == scenario_id), None)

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
        self._scenarios = () if isinstance(listed, ReadFailed) else listed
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
            self._scenarios = (*self._scenarios, stored)
            await self._publish(describe_scenario(stored))
            return stored

    async def change[R](
        self, scenario_id: int, transition: ScenarioTransition[R]
    ) -> StoredScenario | ScenarioRefused | R:
        """Change the state of the scenario ``scenario_id`` by ``transition``, leaving its files
        and command as they are."""
        return await self._change(scenario_id, transition, self._store.update_scenario)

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
            current = self.find(scenario_id)
            if current is None:
                return ScenarioRefused(word_unknown_scenario(scenario_id))
            changed = transition(current)
            if not isinstance(changed, StoredScenario) or changed == current:
                return changed
            return await self._save(changed, write)

    async def _save(
        self, changed: StoredScenario, write: ScenarioWrite
    ) -> StoredScenario | ScenarioRefused:
        if not await write(changed):
            return ScenarioRefused(word_unknown_scenario(changed.id))
        self._scenarios = tuple(
            changed if stored.id == changed.id else stored for stored in self._scenarios
        )
        await self._publish(describe_scenario(changed))
        self.changed(changed)
        return changed

    async def _list(self, session_id: str) -> tuple[StoredScenario, ...] | ReadFailed:
        try:
            return await self._store.list_scenarios(session_id)
        except ReadFailed as error:
            current_span().error(word_unread_scenarios(str(error)), error)
            return error
