from collections.abc import Sequence
from dataclasses import replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenario_history import ScenarioStep, build_proposed_step, show_scenario
from orbit.agent.domain.scenarios import (
    LastRun,
    LoadedScenario,
    Scenario,
    ScenarioFiles,
    StoredScenario,
)
from orbit.protocol import (
    INTERNAL,
    INVALID,
    OWNER_APPROVAL,
    ApproveScenarios,
    CommandRefused,
    Event,
    EventEnvelope,
    HiddenTest,
    ScenarioChanged,
    ScenarioShown,
    ScenarioStepState,
    ShowScenario,
    Snapshot,
)
from orbit.tracing import AttributeKey
from tests.agent_fakes import PLANE_PARTS, FakeStore, Ticks, close, host_for, served
from tests.attach_fakes import EARLIER, OPEN, outcome, stored, viewing
from tests.attach_fakes import workspace as host_over
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import MARKER, SCENARIO
from tests.telemetry_helpers import Traced, read_attributes
from tests.waiting import eventually

HOSTED = replace(SCENARIO, session_id=OPEN)
TEST = ScenarioFiles(
    {"test_login.py": f"assert login(expired) == '{MARKER}'\n"}, ("pytest", "test_login.py")
)
OUTPUT = f"E   AssertionError: {MARKER} was let in"
SEED = 424242
LATER = "A later login is refused too"
PROPOSED = ScenarioStep(SCENARIO.at, "proposed", None, SCENARIO.author)
FIXING = ScenarioStep(SCENARIO.at.replace(hour=11), "fix_queued", "7", None)


def state_of(step: ScenarioStep) -> ScenarioStepState:
    return ScenarioStepState(
        at=step.at,
        kind=step.kind,
        task_id=step.task_id,
        words=step.words,
        count=step.count,
        result=step.result,
    )


def shown_in(events: list[Event]) -> list[ScenarioShown]:
    return [e for e in events if isinstance(e, ScenarioShown)]


async def hosting(store: FakeStore, scenario: Scenario = HOSTED) -> WorkspaceHost:
    host = host_over(store)
    await host.scenarios.add(scenario)
    await host.scenarios.open(OPEN)
    return host


def with_test(store: FakeStore, scenario_id: int = 1) -> FakeStore:
    store.scenario_files[scenario_id] = TEST
    store.scenario_outputs[scenario_id] = LastRun(OUTPUT, SEED)
    return store


async def read_log(host: WorkspaceHost, store: FakeStore) -> list[EventEnvelope]:
    """The events ``store`` logged once a scenario added now is, so every event published
    before it has had its turn to be logged."""
    later = await host.scenarios.add(replace(HOSTED, title=LATER))
    assert isinstance(later, StoredScenario)
    await eventually(lambda: any(is_change_of(later.id, e.payload) for e in store.logged))
    return list(store.logged)


def is_change_of(scenario_id: int, event: Event) -> bool:
    return isinstance(event, ScenarioChanged) and event.scenario_id == scenario_id


async def show(host: WorkspaceHost, command: ShowScenario) -> list[Event]:
    connection = await joined(host, "owner", read=True)
    await say(connection, "show", command)
    return await received(connection)


def test_a_shown_scenario_holds_its_interface_and_history_newest_first_without_a_test() -> None:
    shown = show_scenario(StoredScenario(3, SCENARIO), (PROPOSED, FIXING), None)

    assert shown == ScenarioShown(
        scenario_id=3,
        interface=SCENARIO.interface,
        history=(state_of(FIXING), state_of(PROPOSED)),
    )


def test_a_shown_test_holds_the_files_command_and_last_output_and_no_seed() -> None:
    loaded = LoadedScenario(StoredScenario(3, SCENARIO), TEST, OUTPUT, SEED)

    shown = show_scenario(loaded.stored, (), loaded)

    assert shown.test == HiddenTest(
        files=dict(TEST.files), command=TEST.command, last_output=OUTPUT
    )
    assert str(SEED) not in shown.model_dump_json()


async def test_showing_a_scenario_answers_the_asking_connection_alone_and_logs_nothing() -> None:
    store = FakeStore()
    host = await hosting(store)
    asking, other = await joined(host, "asking", read=True), await joined(host, "other", read=True)
    await say(asking, "show", ShowScenario(scenario_id=1))
    events, others = await received(asking), await received(other)
    logged = await read_log(host, store)
    await host.close()

    assert [shown.scenario_id for shown in shown_in(events)] == [1]
    assert shown_in(others) == []
    assert not any(isinstance(envelope.payload, ScenarioShown) for envelope in logged)


async def test_showing_a_scenario_without_its_test_reads_no_files() -> None:
    store = with_test(FakeStore())
    host = await hosting(store)
    await host.scenarios.add_steps(1, (FIXING,))
    events = await show(host, ShowScenario(scenario_id=1))
    await host.close()

    assert shown_in(events) == [
        ScenarioShown(
            scenario_id=1,
            interface=HOSTED.interface,
            history=(state_of(FIXING), state_of(build_proposed_step(HOSTED))),
        )
    ]
    assert store.scenario_loads == []


async def test_showing_a_scenario_with_its_test_sends_its_files_command_and_last_output() -> None:
    store = with_test(FakeStore())
    host = await hosting(store)
    events = await show(host, ShowScenario(scenario_id=1, test=True))
    await host.close()

    [shown] = shown_in(events)
    assert shown.test == HiddenTest(
        files=dict(TEST.files), command=TEST.command, last_output=OUTPUT
    )
    assert store.scenario_loads == [1]


async def test_a_shown_test_reaches_no_logged_event_nor_a_later_snapshot() -> None:
    store = with_test(FakeStore())
    host = await hosting(store)
    events = await show(host, ShowScenario(scenario_id=1, test=True))
    logged = await read_log(host, store)
    later = await received(await joined(host, "later"))
    await host.close()

    [snapshot] = [e for e in later if isinstance(e, Snapshot)]
    seen = [e for e in [*events, *later] if not isinstance(e, ScenarioShown)]
    assert count_marked(shown_in(events)) == 1
    assert snapshot.scenarios
    assert count_marked([*seen, *logged]) == 0


def count_marked(messages: Sequence[Event | EventEnvelope]) -> int:
    return sum(MARKER in message.model_dump_json() for message in messages)


async def test_showing_a_test_records_the_scenario_id_and_none_of_its_files_on_its_span() -> None:
    traced = Traced()
    store = with_test(FakeStore())
    host = host_for(store=store, clock=Ticks(), new_id=lambda: OPEN, telemetry=traced.telemetry)
    await host.scenarios.add(HOSTED)
    await host.scenarios.open(OPEN)
    served(host, parts=replace(PLANE_PARTS, telemetry=traced.telemetry))
    events = await show(host, ShowScenario(scenario_id=1, test=True))
    await close(host)

    attributes = read_attributes(traced.command("show_scenario"))
    assert count_marked(shown_in(events)) == 1
    assert attributes[AttributeKey.SCENARIO_ID] == 1
    assert not any(MARKER in str(value) for value in attributes.values())


async def test_a_retired_scenario_can_be_shown() -> None:
    host = await hosting(FakeStore(), replace(HOSTED, status="retired"))
    events = await show(host, ShowScenario(scenario_id=1))
    await host.close()

    assert [shown.scenario_id for shown in shown_in(events)] == [1]


async def test_a_scenario_the_session_hasnt_is_refused_as_invalid() -> None:
    store = FakeStore()
    await store.add_scenario(replace(SCENARIO, session_id=EARLIER))
    host = await hosting(store)
    events = await show(host, ShowScenario(scenario_id=1))
    await host.close()

    assert shown_in(events) == []
    assert outcome(events) == CommandRefused(
        command_id="show", code=INVALID, message="No scenario S1."
    )


async def test_a_test_asked_for_once_the_store_no_longer_has_its_scenario_is_refused() -> None:
    store = with_test(FakeStore())
    host = await hosting(store)
    owner = await joined(host, "owner", read=True)
    del store.scenarios[1]
    await say(owner, "show", ShowScenario(scenario_id=1, test=True))
    events = await received(owner)
    await host.close()

    assert shown_in(events) == []
    assert outcome(events) == CommandRefused(
        command_id="show", code=INVALID, message="No scenario S1."
    )


async def test_a_scenario_the_store_cant_read_is_refused_as_internal_showing_nothing() -> None:
    store = FakeStore()
    host = await hosting(store)
    owner = await joined(host, "owner", read=True)
    store.scenario_read_failure = "database is locked"
    await say(owner, "show", ShowScenario(scenario_id=1, test=True))
    events = await received(owner)
    await host.close()

    assert shown_in(events) == []
    assert outcome(events) == CommandRefused(
        command_id="show", code=INTERNAL, message="Orbit couldn't read S1: database is locked"
    )


async def test_a_read_only_view_shows_its_saved_sessions_scenario_from_the_store() -> None:
    store = stored()
    earlier = replace(SCENARIO, session_id=EARLIER)
    await store.add_scenario(earlier, (build_proposed_step(earlier),))
    host = host_over(store)
    viewer = await viewing(host, "viewer")
    await say(viewer, "show", ShowScenario(scenario_id=1))
    events = await received(viewer)
    await host.close()

    assert shown_in(events) == [
        ScenarioShown(
            scenario_id=1,
            interface=earlier.interface,
            history=(state_of(build_proposed_step(earlier)),),
        )
    ]


async def test_a_read_only_view_is_refused_a_scenario_of_the_open_session() -> None:
    host = await hosting(stored())
    viewer = await viewing(host, "viewer")
    await say(viewer, "show", ShowScenario(scenario_id=1))
    events = await received(viewer)
    await host.close()

    assert outcome(events) == CommandRefused(
        command_id="show", code=INVALID, message="No scenario S1."
    )


async def test_a_scenarios_steps_are_shown_with_their_times_after_a_restart() -> None:
    store = FakeStore()
    first = await hosting(store)
    owner = await joined(first, "owner", read=True)
    await say(owner, "approve", ApproveScenarios(scenario_ids=(1,)))
    await received(owner)
    await first.close()
    approved = store.scenario_steps[1][-1]

    second = host_over(store)
    await second.scenarios.open(OPEN)
    events = await show(second, ShowScenario(scenario_id=1))
    await second.close()

    [shown] = shown_in(events)
    assert [(step.kind, step.at, step.words) for step in shown.history] == [
        ("approved", approved.at, OWNER_APPROVAL),
        ("proposed", HOSTED.at, HOSTED.author),
    ]
