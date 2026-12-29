import asyncio
from dataclasses import replace
from functools import partial
from typing import Any

import pytest

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.ports import ContainerPlace, Merge, StorageFailed
from orbit.agent.application.scenario_writing import (
    InterfaceChanges,
    ScenarioRepairs,
    ScenarioWriting,
)
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.scenario_writing import (
    find_interface_changes,
    list_affected_scenarios,
    word_interface_repair,
    word_repair_capped,
)
from orbit.agent.domain.scenarios import (
    ScenarioStatus,
    StoredScenario,
    retire_scenario,
)
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet, StepOutcome, StepPassed, VerificationStep
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import (
    DISPUTED_SCENARIO,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    Event,
    Notice,
    TaskSpec,
    TaskState,
)
from orbit.tracing import AttributeKey, SpanEventName
from tests.agent_fakes import (
    LINT,
    ROLES,
    TRIGGERS,
    FakeHalt,
    FakeStore,
    FakeTree,
    beside_for,
    checking,
    claims_done,
    counted_on,
    desk_for,
    greeted,
    session_for,
)
from tests.agent_fakes import start as start_tasks
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies, PlacedSteps
from tests.habitat_path import LOCAL_MIRROR
from tests.history_tree import HistoryTree
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import (
    FAILED,
    NO_REVIEW,
    STRESS,
    LandingTree,
    list_waiting_to_merge,
    parts_of,
    status,
)
from tests.pair_pods import PairedMail
from tests.scenario_helpers import FILES, add_scenario, add_written_scenario
from tests.scenario_helpers import SCENARIO as LATE_LOGIN
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

BENCH = VerificationStep("Bench", ("pytest", "benchmarks"), "bench")
BENCH_WHEN_READY = Trigger(on="task_landed", checks="bench", guards=("scenario-ready",))
CHANGE = "login takes a token"
SCENARIO = replace(LATE_LOGIN, session_id="session-1")
SUMMARY = f"Add the login\nInterface changed: {CHANGE}"


@pytest.mark.parametrize(
    ("summary", "changes"),
    [
        (f"Did X\nInterface changed: {CHANGE}", (CHANGE,)),
        ("Did X", ()),
        ("", ()),
        (
            "Did X\nInterface changed: login takes a token\nInterface changed: logout is gone",
            (CHANGE, "logout is gone"),
        ),
        (f"Did X\n   Interface changed: {CHANGE}", (CHANGE,)),
        (f"Did X\ninterface changed: {CHANGE}", ()),
        (f"Did X, Interface changed: {CHANGE}", ()),
        ("Did X\nInterface changed:   ", ()),
    ],
    ids=[
        "one line",
        "no line",
        "empty",
        "two lines",
        "leading spaces",
        "lower case",
        "mid line",
        "nothing said",
    ],
)
def test_interface_changes_are_the_text_after_each_line_starting_so(
    summary: str, changes: tuple[str, ...]
) -> None:
    assert find_interface_changes(summary) == changes


def stored_scenario(
    scenario_id: int, needs: tuple[str, ...], status: ScenarioStatus = "waiting"
) -> StoredScenario:
    return StoredScenario(scenario_id, replace(SCENARIO, needs=needs, status=status))


def test_the_affected_scenarios_are_those_needing_the_task_and_not_retired() -> None:
    scenarios = (
        stored_scenario(1, ("7",)),
        stored_scenario(2, ("3",)),
        stored_scenario(3, ("3", "7"), "failing"),
        retire_scenario(stored_scenario(4, ("7",))),
    )

    assert [stored.id for stored in list_affected_scenarios(scenarios, "7")] == [1, 3]


def test_an_interface_repair_prompt_carries_the_lines_the_scenario_and_its_sentence() -> None:
    prompt = word_interface_repair(stored_scenario(1, ("7",)), "7", [CHANGE, "logout is gone."])

    assert prompt == (
        "Repair hidden scenario S1: A late login is refused\n\n"
        "Task 7 changed a declared interface this scenario may call: login takes a token;"
        " logout is gone. Check that S1 still binds to the declared interface, and save it"
        " again. Call read_scenario with id 1 for its files and command.\n\n"
        f"Sentence: {SCENARIO.sentence}"
    )


class Changing:
    """Interface changes over :attr:`scenarios`, held in :attr:`store`, whose writer's repairs go
    on :attr:`board` and whose notices to the owner on :attr:`published`."""

    def __init__(self) -> None:
        self.published: list[Event] = []
        self.store = FakeStore()
        self.scenarios = Scenarios(self.store, self.publish)
        self.board = TaskBoard()
        writing = ScenarioWriting(
            Tasks(self.board, self.publish), lambda: ROLES, ignore_change, tuple
        )
        self.changes = InterfaceChanges(self.scenarios, ScenarioRepairs(writing, self.publish))

    async def publish(self, event: Event) -> None:
        self.published.append(event)

    async def land(self, task_id: str, *changes: str) -> None:
        state = TaskState(id=task_id, task=TaskSpec(prompt="Do it."), status="completed")
        await self.changes.hear_landed(state, changes)

    def status(self, scenario_id: int) -> ScenarioStatus | None:
        stored = self.scenarios.find(scenario_id)
        return None if stored is None else stored.scenario.status

    def writers(self) -> list[str]:
        return [
            state.task.prompt
            for state in self.board.tasks
            if state.task.role == SCENARIO_WRITER and state.origin == SCENARIO_ORIGIN
        ]

    def notices(self) -> list[Notice]:
        return [event for event in self.published if isinstance(event, Notice)]


async def test_a_changed_interface_disputes_the_scenario_needing_it_and_queues_its_writer() -> None:
    changing = Changing()
    first = await add_written_scenario(changing.scenarios, replace(SCENARIO, needs=("7",)), FILES)
    second = await add_written_scenario(changing.scenarios, replace(SCENARIO, needs=("3",)), FILES)

    await changing.land("7", CHANGE)

    assert changing.status(first.id) == DISPUTED_SCENARIO
    assert changing.status(second.id) == "waiting"
    disputed = changing.scenarios.find(first.id)
    assert disputed is not None
    assert changing.writers() == [word_interface_repair(disputed, "7", (CHANGE,))]
    assert FILES.files["test_x.py"] not in changing.writers()[0]


async def test_a_second_change_while_the_repair_is_pending_queues_no_other_writer() -> None:
    changing = Changing()
    await add_written_scenario(changing.scenarios, replace(SCENARIO, needs=("7",)), FILES)

    await changing.land("7", CHANGE)
    await changing.land("7", "logout is gone")

    assert len(changing.writers()) == 1


async def test_a_scenario_at_its_write_cap_is_disputed_with_no_writer_and_the_owner_told() -> None:
    changing = Changing()
    stored = await add_scenario(changing.scenarios, replace(SCENARIO, needs=("7",)))
    for _ in range(3):
        await changing.scenarios.save_files(stored.id, FILES)

    await changing.land("7", CHANGE)

    assert changing.status(stored.id) == DISPUTED_SCENARIO
    assert changing.writers() == []
    capped = changing.scenarios.find(stored.id)
    assert capped is not None
    assert changing.notices() == [Notice(message=word_repair_capped(capped))]


async def test_a_retired_scenario_needing_the_task_is_left_alone() -> None:
    changing = Changing()
    stored = await add_written_scenario(changing.scenarios, replace(SCENARIO, needs=("7",)), FILES)
    await changing.scenarios.change(stored.id, retire_scenario)

    await changing.land("7", CHANGE)

    assert changing.status(stored.id) == "retired"
    assert changing.writers() == []


async def test_a_dispute_the_store_cant_save_is_noted_and_queues_no_writer() -> None:
    changing = Changing()
    stored = await add_written_scenario(changing.scenarios, replace(SCENARIO, needs=("7",)), FILES)
    changing.store.scenario_failure = "disk full"
    traced = Traced()

    with traced.telemetry.span("landing"):
        await changing.land("7", CHANGE)

    [span] = traced.spans("landing")
    assert [event.name for event in span.events] == [SpanEventName.SCENARIO_UNSAVED]
    error = StorageFailed("disk full", "orbit.db", "disk full", StorageErrorKind.UNKNOWN)
    assert dict(span.events[0].attributes or {}) == {
        AttributeKey.SCENARIO_ID: stored.id,
        AttributeKey.ERROR_MESSAGE: str(error),
    }
    assert changing.status(stored.id) == "waiting"
    assert changing.writers() == []


class PassingSteps:
    """A step runner passing every step, recording the name of each run."""

    def __init__(self) -> None:
        self.runs: list[str] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs.append(step.name)
        return StepPassed("all good")


def host(steps: PassingSteps, *summaries: str, **options: Any) -> WorkspaceHost:
    session, _, _ = session_for(
        *(partial(claims_done, summary=summary) for summary in summaries),
        verification=checking((LINT,), steps),
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR, FakeSpecCopies()),
        **{"tree": FakeTree(), **options},
    )
    return session


def list_writers(session: WorkspaceHost) -> list[str]:
    return [
        state.task.prompt for state in session._board.tasks if state.task.role == SCENARIO_WRITER
    ]


async def land_both(session: WorkspaceHost, steps: PassingSteps) -> None:
    await start_tasks(session, "First.", "Second.")
    await eventually(lambda: session._board.get("2").status == "completed")
    await eventually(lambda: steps.runs.count(LINT.name) == 2)
    await quiet_within(0.5)


async def test_a_landing_saying_its_interface_changed_runs_its_scenarios_others_alone() -> None:
    steps = PassingSteps()
    session = host(steps, "Add the logout", SUMMARY)
    other = await add_written_scenario(session._scenarios, replace(SCENARIO, needs=("1",)), FILES)
    changed = await add_written_scenario(session._scenarios, replace(SCENARIO, needs=("2",)), FILES)

    await land_both(session, steps)
    await eventually(lambda: steps.runs.count(f"S{other.id}") == 2)
    await session.close()

    assert f"S{changed.id}" not in steps.runs
    stored = session._scenarios.find(changed.id)
    assert stored is not None
    assert stored.scenario.status == DISPUTED_SCENARIO
    [writer] = list_writers(session)
    assert CHANGE in writer
    assert f"S{changed.id}" in writer


async def test_a_landing_saying_nothing_of_its_interface_runs_its_scenarios() -> None:
    steps = PassingSteps()
    session = host(steps, "Add the logout", "Add the login")
    changed = await add_written_scenario(session._scenarios, replace(SCENARIO, needs=("2",)), FILES)

    await land_both(session, steps)
    await eventually(lambda: f"S{changed.id}" in steps.runs)
    await session.close()

    stored = session._scenarios.find(changed.id)
    assert stored is not None
    assert stored.scenario.status == "passing"
    assert list_writers(session) == []


@pytest.mark.parametrize(
    ("summary", "bench_runs"),
    [(SUMMARY, 0), ("Add the login", 1)],
    ids=["interface changed", "interface kept"],
)
async def test_a_changed_interface_disputes_its_scenario_before_the_landings_triggers_decide(
    summary: str, bench_runs: int
) -> None:
    steps = PassingSteps()
    session = host(
        steps,
        summary,
        sets=(CheckSet("bench", (BENCH,)),),
        triggers={**TRIGGERS, "bench": BENCH_WHEN_READY},
    )
    await add_written_scenario(session._scenarios, replace(SCENARIO, needs=("1",)), FILES)

    await start_tasks(session, "First.")
    await eventually(lambda: session._board.get("1").status == "completed")
    await quiet_within(0.5)
    await session.close()

    assert steps.runs.count(BENCH.name) == bench_runs


KEPT = Hold("stress", "base", "Stress tests", FAILED, 1)

CONFLICT = Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")


def held_host(
    steps: PassingSteps, store: FakeStore, tree: LandingTree, **options: Any
) -> WorkspaceHost:
    return host(
        steps,
        SUMMARY,
        sets=(STRESS,),
        tree=tree,
        store=store,
        triggers=NO_REVIEW,
        **options,
    )


async def complete_while_held(session: WorkspaceHost) -> StoredScenario:
    _, holds = parts_of(session)
    await greeted(session)
    stored = await add_written_scenario(session._scenarios, replace(SCENARIO, needs=("1",)), FILES)
    await eventually(lambda: holds.held)
    await start_tasks(session, "First.")
    await eventually(lambda: status(session, "1")() == "completed")
    assert list_waiting_to_merge(session) == ("1",)
    return stored


async def release(session: WorkspaceHost) -> None:
    sets, holds = parts_of(session)
    sets.run("stress", "nightly")
    await eventually(lambda: not holds.held and list_waiting_to_merge(session) == ())
    await quiet_within(0.5)
    await session.close()


def assert_disputed_with_writer(
    session: WorkspaceHost, steps: PassingSteps, scenario_id: int
) -> None:
    disputed = session._scenarios.find(scenario_id)
    assert disputed is not None
    assert disputed.scenario.status == DISPUTED_SCENARIO
    assert list_writers(session) == [word_interface_repair(disputed, "1", (CHANGE,))]
    assert f"S{scenario_id}" not in steps.runs


async def test_held_work_saying_its_interface_changed_disputes_its_scenario_as_it_lands() -> None:
    steps, store = PassingSteps(), FakeStore()
    store.holds = (KEPT,)
    session = held_host(steps, store, LandingTree())
    stored = await complete_while_held(session)

    await release(session)

    assert_disputed_with_writer(session, steps, stored.id)


async def test_held_work_whose_stacked_merge_fails_leaves_its_scenario_and_queues_no_writer() -> (
    None
):
    steps, store = PassingSteps(), FakeStore()
    store.holds = (KEPT,)
    session = held_host(steps, store, LandingTree(CONFLICT))
    stored = await complete_while_held(session)

    await release(session)

    assert list_writers(session) == []
    kept = session._scenarios.find(stored.id)
    assert kept is not None
    assert kept.scenario.status == "waiting"


async def test_held_work_saying_its_interface_changed_still_disputes_after_a_restart() -> None:
    steps, store, tree = PassingSteps(), FakeStore(), LandingTree()
    store.holds = (KEPT,)
    first = held_host(steps, store, tree)
    stored = await complete_while_held(first)
    await first.close()
    assert [each.interface_changes for each in store.saved[-1].waiting] == [(CHANGE,)]

    reopened = held_host(steps, store, tree, new_id=lambda: "session-2")
    await reopened.open_latest()
    _, holds = parts_of(reopened)
    await counted_on(reopened)
    await eventually(lambda: holds.held and list_waiting_to_merge(reopened) == ("1",))
    await release(reopened)

    assert_disputed_with_writer(reopened, steps, stored.id)


def parking_lane(changing: Changing) -> tuple[WorkLane, str]:
    tasks = Tasks(TaskBoard(), ignore_awaited)
    paired = tasks.board.add(TaskSpec(prompt="Task 0."))
    tree = HistoryTree(("src/api.py",))
    summary = partial(claims_done, summary=SUMMARY)
    desk = desk_for(ignore_awaited, summary, tree=tree, triggers=NO_REVIEW)
    desk.pairs = PairedMail({paired}, lambda task_id: tasks.board.get(task_id).fixes)
    verifying = checking((), PlacedSteps()).verification
    verifier = Verifier(verifying, tuple, tasks, ignore_awaited, tree)
    parts = HoldParts(
        tasks,
        lambda: ROLES,
        tree,
        ignore_awaited,
        FakeStore(),
        FakeHalt(),
        ignore_change,
        ignore_change,
    )
    beside = beside_for(
        desk, tasks, holds=MergeHolds((), 3, parts), interfaces=changing.changes.hear_landed
    )
    return WorkLane(desk, tasks, verifier, beside), paired


async def test_parked_work_saying_its_interface_changed_still_disputes_after_a_restart() -> None:
    changing = Changing()
    lane, paired = parking_lane(changing)
    needing = replace(SCENARIO, needs=(paired,))
    stored = await add_written_scenario(changing.scenarios, needing, FILES)
    assert await asyncio.wait_for(lane.run(), 5) == "finished"
    saved = lane.parked
    assert [each.interface_changes for each in saved] == [(CHANGE,)]

    lane.reset()
    lane.reset(parked=saved)
    assert await lane.land_parked(paired) is None

    disputed = changing.scenarios.find(stored.id)
    assert disputed is not None
    assert disputed.scenario.status == DISPUTED_SCENARIO
    assert changing.writers() == [word_interface_repair(disputed, paired, (CHANGE,))]
