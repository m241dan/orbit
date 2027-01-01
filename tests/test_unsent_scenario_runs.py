import asyncio
from collections.abc import Callable, Collection
from dataclasses import replace

import pytest

from orbit.agent.domain.autopilot import find_stuck_scenarios
from orbit.agent.domain.scenarios import (
    WRITTEN_SCENARIO,
    ScenarioCommand,
    StoredScenario,
    UnrecordedRunReason,
    UnrecordedRuns,
    approve_scenario,
)
from orbit.agent.domain.verification import KILL_RETRIES, StepKilled
from orbit.execution import ignore_change
from orbit.protocol import (
    APPROVED_SCENARIO,
    ActivateSession,
    Event,
    OwnershipOffered,
    TakeOwnership,
)
from orbit.protocol.scenarios import STUCK_RUNS
from tests.agent_fakes import (
    OWNER,
    FakeLock,
    FakeStore,
    FakeTree,
    Steps,
    events_until,
    send,
    session_for,
    verified,
)
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import FILES, MARKER, SCENARIO, ScenarioSetRun
from tests.session_builders import OPEN, opened, saved
from tests.task_clocks import NOW
from tests.waiting import eventually

LOCKED = "database is locked"
OTHER = "other"
STUCK = f"gave no result in its last {STUCK_RUNS} runs"


def is_offered(event: Event) -> bool:
    return isinstance(event, OwnershipOffered)


class HookedReads(FakeStore):
    """A store calling the first of :attr:`hooks` left before each read of scenario commands,
    taking it off, so a hook may fail that read or change what it finds."""

    def __init__(self) -> None:
        super().__init__()
        self.hooks: list[Callable[[], None]] = []

    async def read_scenario_commands(
        self, scenario_ids: Collection[int]
    ) -> tuple[ScenarioCommand, ...]:
        if self.hooks:
            self.hooks.pop(0)()
        return await super().read_scenario_commands(scenario_ids)


def lock(store: FakeStore) -> Callable[[], None]:
    def fail() -> None:
        store.scenario_read_failure = LOCKED

    return fail


def unlock(store: FakeStore) -> Callable[[], None]:
    def clear() -> None:
        store.scenario_read_failure = None

    return clear


async def killed_once(run: ScenarioSetRun[HookedReads]) -> int:
    scenario_id = await run.add()
    await run.scenarios.change(scenario_id, approve_scenario)
    run.series = {f"S{scenario_id}": [StepKilled(MARKER)] * (KILL_RETRIES + 1)}
    return scenario_id


def find(run: ScenarioSetRun[HookedReads], scenario_id: int) -> StoredScenario:
    stored = run.scenarios.find(scenario_id)
    assert stored is not None
    return stored


async def test_a_killed_runs_retry_whose_commands_cant_be_read_once_runs_again() -> None:
    store = HookedReads()
    run = ScenarioSetRun(store)
    scenario_id = await killed_once(run)
    store.hooks = [ignore_change, lock(store), unlock(store)]

    assert run.runs.fire("scenarios") is True
    await eventually(lambda: len(run.results) == 2)

    assert [result.verdicts for result in run.results] == [
        ((f"S{scenario_id}", "killed"),),
        ((f"S{scenario_id}", "passed"),),
    ]
    assert run.status(scenario_id) == "passing"
    assert run.counted(scenario_id) is None


async def test_a_killed_runs_retry_whose_commands_stay_unread_is_counted_until_stuck() -> None:
    store = HookedReads()
    run = ScenarioSetRun(store)
    scenario_id = await killed_once(run)
    store.hooks = [ignore_change, lock(store)]

    assert run.runs.fire("scenarios") is True
    await eventually(lambda: run.counted(scenario_id) == UnrecordedRuns(STUCK_RUNS, NOW, "unsent"))
    await quiet_within(1)

    assert run.firing.fired == ["scenarios"]
    assert run.runs.running == frozenset()
    assert find_stuck_scenarios([find(run, scenario_id)], [], 3) == ((scenario_id, STUCK),)


async def test_a_killed_runs_retry_finding_no_set_runs_is_counted_until_stuck() -> None:
    store = HookedReads()
    run = ScenarioSetRun(store)
    scenario_id = await killed_once(run)

    def drop_sets() -> None:
        run.sets = None

    store.hooks = [ignore_change, drop_sets]

    assert run.runs.fire("scenarios") is True
    await eventually(lambda: run.counted(scenario_id) == UnrecordedRuns(STUCK_RUNS, NOW, "unsent"))
    await quiet_within(1)

    assert run.runs.running == frozenset()
    assert find_stuck_scenarios([find(run, scenario_id)], [], 3) == ((scenario_id, STUCK),)


async def test_a_fired_run_whose_commands_cant_be_read_counts_and_runs_again() -> None:
    store = HookedReads()
    run = ScenarioSetRun(store)
    scenario_id = await run.add()
    store.hooks = [lock(store), unlock(store)]

    assert run.runs.fire("scenarios") is True
    await eventually(lambda: len(run.results) == 1)

    assert run.results[0].verdicts == ((f"S{scenario_id}", "passed"),)
    assert run.status(scenario_id) == "passing"


async def test_an_unsent_count_that_cant_be_saved_fires_nothing_more() -> None:
    store = HookedReads()
    run = ScenarioSetRun(store)
    scenario_id = await run.add()

    def fail_all() -> None:
        store.scenario_read_failure = LOCKED
        store.scenario_failure = "disk full"

    store.hooks = [fail_all]

    assert run.runs.fire("scenarios") is True
    await eventually(lambda: run.runs.running == frozenset())
    await quiet_within(1)

    assert run.counted(scenario_id) is None
    assert run.firing.fired == []


async def test_a_fired_scenario_retired_as_its_commands_are_read_runs_and_counts_nothing() -> None:
    store = HookedReads()
    run = ScenarioSetRun(store)
    scenario_id = await run.add()

    def retire() -> None:
        store.scenarios[scenario_id] = replace(store.scenarios[scenario_id], status="retired")

    store.hooks = [retire]

    assert run.runs.fire("scenarios") is True
    await eventually(lambda: run.runs.running == frozenset())
    await quiet_within(1)

    assert run.firing.fired == []
    assert run.counted(scenario_id) is None


async def stored_with(store: FakeStore, unrecorded: UnrecordedRuns) -> int:
    first = ScenarioSetRun(store)
    scenario_id = await first.add()
    await first.scenarios.change(scenario_id, approve_scenario)
    await first.scenarios.change(
        scenario_id,
        lambda stored: replace(stored, scenario=replace(stored.scenario, unrecorded=unrecorded)),
    )
    return scenario_id


async def reopened(store: FakeStore) -> ScenarioSetRun[FakeStore]:
    run = ScenarioSetRun(store)
    await run.scenarios.open("s1")
    return run


@pytest.mark.parametrize("reason", ["killed", "unprepared", "unsent"])
async def test_a_scenario_stored_killed_below_stuck_runs_runs_once_its_scenarios_reopen(
    reason: UnrecordedRunReason,
) -> None:
    store = FakeStore()
    scenario_id = await stored_with(store, UnrecordedRuns(1, NOW, reason))
    run = await reopened(store)

    assert run.runs.fire_retried("scenarios") is True
    await eventually(lambda: len(run.results) == 1)

    assert run.firing.fired == ["scenarios"]
    assert run.status(scenario_id) == "passing"


@pytest.mark.parametrize(
    "unrecorded",
    [
        UnrecordedRuns(STUCK_RUNS, NOW, "killed"),
        UnrecordedRuns(1, NOW, "unstarted"),
        UnrecordedRuns(1, NOW, "unconfirmed"),
    ],
    ids=["stuck", "unstarted", "unconfirmed"],
)
async def test_a_scenario_stored_without_a_retry_doesnt_run_as_its_scenarios_reopen(
    unrecorded: UnrecordedRuns,
) -> None:
    store = FakeStore()
    await stored_with(store, unrecorded)
    run = await reopened(store)

    assert run.runs.fire_retried("scenarios") is False
    await quiet_within(1)

    assert run.firing.fired == []


async def test_a_retried_scenario_a_run_holds_isnt_run_again_as_its_scenarios_reopen() -> None:
    store = FakeStore()
    scenario_id = await stored_with(store, UnrecordedRuns(1, NOW, "killed"))
    run = await reopened(store)
    run.gate = asyncio.Event()
    assert run.runs.fire_retried("scenarios") is True
    await eventually(lambda: len(run.ran) == 1)

    assert scenario_id in run.runs.running
    assert run.runs.fire_retried("scenarios") is False
    run.gate.set()
    await run.ended()


class NotedReads(FakeStore):
    """A store noting the ids of each read of scenario commands in :attr:`read`."""

    def __init__(self) -> None:
        super().__init__()
        self.read: list[tuple[int, ...]] = []

    async def read_scenario_commands(
        self, scenario_ids: Collection[int]
    ) -> tuple[ScenarioCommand, ...]:
        self.read.append(tuple(scenario_ids))
        return await super().read_scenario_commands(scenario_ids)


async def store_for_host(
    unrecorded: UnrecordedRuns, session_id: str = OPEN
) -> tuple[NotedReads, int]:
    store = NotedReads()
    scenario = replace(
        SCENARIO,
        session_id=session_id,
        approval=APPROVED_SCENARIO,
        writing=WRITTEN_SCENARIO,
        unrecorded=unrecorded,
    )
    scenario_id = await store.add_scenario(scenario)
    store.scenario_files[scenario_id] = FILES
    return store, scenario_id


async def test_a_host_started_over_a_scenario_stored_killed_runs_it_again() -> None:
    store, scenario_id = await store_for_host(UnrecordedRuns(1, NOW, "killed"))
    host, _, _ = session_for(store=store, verification=verified(Steps()))
    host.start_background()

    await eventually(lambda: (scenario_id,) in store.read)

    await host.close()


async def test_a_host_switched_to_a_session_with_a_scenario_stored_killed_runs_it_again() -> None:
    store, scenario_id = await store_for_host(UnrecordedRuns(1, NOW, "killed"), OTHER)
    store.saved = [saved(OTHER)]
    host, _, _ = session_for(store=store, verification=verified(Steps()))
    host.start_background()
    await quiet_within(1)
    assert store.read == []

    await opened(host, ActivateSession(session=OTHER))

    await eventually(lambda: (scenario_id,) in store.read)
    await host.close()


async def test_a_host_started_over_a_scenario_stored_stuck_doesnt_run_it() -> None:
    store, _ = await store_for_host(UnrecordedRuns(STUCK_RUNS, NOW, "killed"))
    host, _, _ = session_for(store=store, verification=verified(Steps()))
    host.start_background()
    await eventually(lambda: host.scenarios.stored != ())
    await quiet_within(1)

    assert store.read == []
    await host.close()


async def test_a_read_only_host_runs_a_scenario_stored_killed_only_once_it_takes_over() -> None:
    store, scenario_id = await store_for_host(UnrecordedRuns(1, NOW, "killed"))
    host, _, _ = session_for(owner=OWNER, lock=FakeLock(free=True), tree=FakeTree(), store=store)
    await events_until(host, is_offered)
    await eventually(lambda: host.scenarios.stored != ())
    await quiet_within(1)
    assert store.read == []

    await send(host, TakeOwnership(take=True))

    await eventually(lambda: (scenario_id,) in store.read)
    await host.close()


async def test_retried_scenarios_dont_run_as_they_reopen_without_sets() -> None:
    store = FakeStore()
    await stored_with(store, UnrecordedRuns(1, NOW, "killed"))
    run = await reopened(store)
    run.sets = None

    assert run.runs.fire_retried("scenarios") is False
    await quiet_within(1)

    assert run.firing.fired == []
