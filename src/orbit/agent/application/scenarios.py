import asyncio
from collections.abc import Callable

from orbit.agent.application.ports import Publish, ReadFailed, SessionStore
from orbit.agent.domain.scenarios import (
    Scenario,
    ScenarioRefused,
    StoredScenario,
    describe_scenario,
    word_unknown_scenario,
    word_unread_scenarios,
)
from orbit.protocol import INTERNAL, ErrorOccurred, ScenarioChanged
from orbit.tracing import current_span

type ScenarioTransition = Callable[[StoredScenario], StoredScenario | ScenarioRefused]


class Scenarios:
    """The open session's hidden scenarios, kept in ``store`` and each change published with
    ``publish``. Adds and changes are made one at a time; a failed save raises
    :class:`StoreFailed`, leaving the scenarios and frontends as they were."""

    def __init__(self, store: SessionStore, publish: Publish) -> None:
        self._store = store
        self._publish = publish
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
        """The open session's scenario ``scenario_id`` as held, files included, if it has one."""
        return next((stored for stored in self._scenarios if stored.id == scenario_id), None)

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

    async def add(self, scenario: Scenario) -> StoredScenario:
        async with self._changing:
            scenario_id = await self._store.add_scenario(scenario)
            stored = StoredScenario(scenario_id, scenario)
            self._scenarios = (*self._scenarios, stored)
            await self._publish(describe_scenario(stored))
            return stored

    async def change(
        self, scenario_id: int, transition: ScenarioTransition
    ) -> StoredScenario | ScenarioRefused:
        async with self._changing:
            current = self.find(scenario_id)
            if current is None:
                return ScenarioRefused(word_unknown_scenario(scenario_id))
            changed = transition(current)
            if isinstance(changed, ScenarioRefused) or changed == current:
                return changed
            return await self._save(changed)

    async def _save(self, changed: StoredScenario) -> StoredScenario | ScenarioRefused:
        if not await self._store.update_scenario(changed):
            return ScenarioRefused(word_unknown_scenario(changed.id))
        self._scenarios = tuple(
            changed if stored.id == changed.id else stored for stored in self._scenarios
        )
        await self._publish(describe_scenario(changed))
        return changed

    async def _list(self, session_id: str) -> tuple[StoredScenario, ...] | ReadFailed:
        try:
            return await self._store.list_scenarios(session_id)
        except ReadFailed as error:
            current_span().error(word_unread_scenarios(str(error)), error)
            return error
