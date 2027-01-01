import asyncio
from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import (
    HiddenFilesUnread,
    ReadFailed,
    StorageFailed,
)
from orbit.agent.application.set_runs import SetResult
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.proofs import ALREADY_FIXED
from orbit.agent.domain.scenarios import (
    LoadedScenario,
    ScenarioCommand,
    StoredScenario,
    UnrecordedRuns,
    approve_scenario,
    dispute_scenario,
    edit_scenario,
    retire_scenario,
)
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.agent.domain.verification import (
    SCENARIO_SET,
    CheckSet,
    StepFailed,
    StepKilled,
    VerificationStep,
)
from orbit.protocol import (
    SCENARIO_WRITER,
    ScenarioChanged,
    TaskState,
    UnrecordedRunsState,
)
from orbit.protocol.scenarios import STUCK_RUNS
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.agent_fakes import (
    LINT,
    FakeStore,
    FakeTree,
    Steps,
    agent_exited,
    board,
    checking,
    claims_done,
    events_until,
    session_for,
    settle,
    start,
)
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies
from tests.habitat_path import LOCAL_MIRROR
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import (
    FILES,
    LANDED,
    MARKER,
    OTHER_FILES,
    SCENARIO,
    ScenarioSetRun,
    add_written_scenario,
)
from tests.task_clocks import NOW
from tests.telemetry_helpers import Traced
from tests.waiting import eventually


class SavingFails(FakeStore):
    """A store whose saves of the scenarios named in :attr:`refused` fail, with every other
    scenario saved with them, as do its next :attr:`failing_saves` saves of many, whose reads of
    those
    in :attr:`unreadable` fail, whose reads wait for :attr:`load_gate` while it's set, noting
    one began in :attr:`loading` and one ended in :attr:`loaded`, and noting the ids each read
    of commands asked for in :attr:`command_reads` and each scenario loaded in :attr:`loads`."""

    def __init__(self) -> None:
        super().__init__()
        self.refused: set[int] = set()
        self.failing_saves = 0
        self.unreadable: set[int] = set()
        self.load_gate: asyncio.Event | None = None
        self.loading = asyncio.Event()
        self.loaded = asyncio.Event()
        self.command_reads: list[list[int]] = []
        self.loads: list[int] = []

    async def update_scenario(self, stored: StoredScenario) -> bool:
        if stored.id in self.refused:
            raise StorageFailed("disk full", "orbit.db", "disk full", StorageErrorKind.UNKNOWN)
        return await super().update_scenario(stored)

    async def update_scenarios(self, changed: Collection[StoredScenario]) -> frozenset[int]:
        failing = self.failing_saves > 0
        self.failing_saves -= 1 if failing else 0
        if failing or any(stored.id in self.refused for stored in changed):
            raise StorageFailed("disk full", "orbit.db", "disk full", StorageErrorKind.UNKNOWN)
        return await super().update_scenarios(changed)

    async def load_scenario(self, scenario_id: int) -> LoadedScenario | None:
        self.loads.append(scenario_id)
        async with self._reading((scenario_id,)):
            return await super().load_scenario(scenario_id)

    async def read_scenario_commands(
        self, scenario_ids: Collection[int]
    ) -> tuple[ScenarioCommand, ...]:
        self.command_reads.append(list(scenario_ids))
        async with self._reading(scenario_ids):
            return await super().read_scenario_commands(scenario_ids)

    @asynccontextmanager
    async def _reading(self, scenario_ids: Collection[int]) -> AsyncIterator[None]:
        self.loading.set()
        if self.load_gate is not None:
            await asyncio.wait_for(self.load_gate.wait(), 5)
        try:
            unread = sorted(set(scenario_ids) & self.unreadable)
            if unread:
                raise ReadFailed(f"Couldn't read the scenario S{unread[0]}")
            yield
        finally:
            self.loaded.set()


ALREADY_FIXED_TASK = LANDED.model_copy(update={"commit": None, "reason": ALREADY_FIXED})


def start_run(tasks: tuple[TaskState, ...] = (LANDED,)) -> ScenarioSetRun[SavingFails]:
    return ScenarioSetRun(SavingFails(), tasks)


def recorded_text(span: ReadableSpan) -> str:
    events = [(event.name, dict(event.attributes or {})) for event in span.events]
    return repr((dict(span.attributes or {}), events, span.status.description))


def unrun_events(span: ReadableSpan) -> list[dict[str, Any]]:
    return [
        dict(event.attributes or {})
        for event in span.events
        if event.name == SpanEventName.SCENARIO_UNRUN
    ]


def list_unread_ids(span: ReadableSpan) -> list[object]:
    return [
        dict(event.attributes or {})[AttributeKey.SCENARIO_ID]
        for event in span.events
        if event.name == SpanEventName.SCENARIO_UNREAD
    ]


async def test_firing_with_no_scenario_ready_runs_nothing() -> None:
    run = start_run(tasks=())
    await run.add(SCENARIO)

    assert run.runs.fire("scenarios") is False
    assert run.events[2:] == [] and run.ran == []


async def test_a_scenario_needing_a_task_gone_from_the_board_runs_once_the_rest_land() -> None:
    run = start_run(tasks=(LANDED,))
    scenario_id = await run.add(replace(SCENARIO, needs=("1", "9")))

    assert run.runs.fire("scenarios") is True
    await run.ended()

    assert run.ran == [f"S{scenario_id}"]


async def test_a_scenario_whose_only_need_was_already_fixed_runs() -> None:
    run = start_run(tasks=(ALREADY_FIXED_TASK,))
    scenario_id = await run.add(SCENARIO)

    assert run.runs.count_ready() == 1
    assert run.runs.fire("scenarios") is True
    await run.ended()

    assert run.ran == [f"S{scenario_id}"]


async def test_a_scenario_needing_an_already_fixed_task_and_a_pending_one_waits() -> None:
    pending = TaskState(id="2", task=LANDED.task, status="pending")
    run = start_run(tasks=(ALREADY_FIXED_TASK, pending))
    await run.add(replace(SCENARIO, needs=("1", "2")))

    assert run.runs.count_ready() == 0
    assert run.runs.fire("scenarios") is False


async def test_firing_without_set_runs_runs_nothing() -> None:
    run = start_run()
    await run.add(SCENARIO)
    run.sets = None

    assert run.runs.fire("scenarios") is False


async def test_firing_with_two_ready_runs_one_run_of_their_two_steps() -> None:
    run = start_run()
    first, second = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)

    assert run.runs.fire("scenarios") is True
    await run.ended()

    assert run.firing.list_given_steps() == [[f"S{first}", f"S{second}"]]
    assert run.ran == [f"S{first}", f"S{second}"]
    assert run.commands == [FILES.command, OTHER_FILES.command]
    assert [files for _, files in run.copies.hidden] == [FILES.files, OTHER_FILES.files]
    assert len(run.exits()) == 1


async def test_a_run_records_each_scenario_as_passing_or_failing_without_its_output() -> None:
    run = start_run()
    first, second = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    run.outcomes = {f"S{second}": StepFailed(MARKER, 1)}
    before = len(run.changes())

    run.runs.fire("scenarios")
    await run.ended(2)

    assert (run.status(first), run.status(second)) == ("passing", "failing")
    assert [(c.scenario_id, c.status) for c in run.changes()[before:]] == [
        (first, "passing"),
        (second, "waiting"),
        (second, "failing"),
    ]
    assert [event for event in run.events if MARKER in repr(event)] == []
    spans = [*run.traced.spans(SpanName.VERIFY_STEP), *run.traced.spans(SpanName.CHECK_SET)]
    assert [span for span in spans if MARKER in recorded_text(span)] == []


async def test_a_draft_scenario_runs_and_stays_a_draft() -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    run.outcomes = {f"S{scenario_id}": StepFailed(MARKER, 1)}

    run.runs.fire("scenarios")
    await run.ended()

    stored = run.scenarios.find(scenario_id)
    assert stored is not None
    assert (stored.scenario.approval, stored.scenario.status) == ("draft", "failing")


async def test_a_killed_step_leaves_its_status_notes_its_verdict_and_runs_until_stuck() -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    run.outcomes = {f"S{scenario_id}": StepKilled(MARKER)}

    run.runs.fire("scenarios")
    await run.ended(STUCK_RUNS)
    await quiet_within(1)

    spans = run.traced.spans(SpanName.CHECK_SET)
    assert run.status(scenario_id) == "waiting"
    assert run.counted(scenario_id) == UnrecordedRuns(STUCK_RUNS, NOW, "killed")
    assert len(run.firing.given) == STUCK_RUNS
    assert [unrun_events(span) for span in spans] == [
        [{AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_VERDICT: "killed"}]
    ] * STUCK_RUNS
    assert [span for span in spans if MARKER in recorded_text(span)] == []


async def test_a_step_that_cant_start_leaves_its_scenario_as_it_was() -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    run.outcomes = {f"S{scenario_id}": StepFailed("no podman")}

    run.runs.fire("scenarios")
    await run.ended()

    assert run.status(scenario_id) == "waiting"
    assert run.counted(scenario_id) == UnrecordedRuns(1, NOW, "unstarted")
    assert unrun_events(run.set_span()) == [
        {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_VERDICT: "unstarted"}
    ]


async def test_a_run_whose_workroom_cant_be_made_gives_every_step_unstarted() -> None:
    run = start_run()
    first, second = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    run.no_room_for = {f"S{first}", f"S{second}"}

    run.runs.fire("scenarios")
    await run.ended(STUCK_RUNS)
    await quiet_within(1)

    result = run.results[0]
    assert result.verdicts == ((f"S{first}", "unstarted"), (f"S{second}", "unstarted"))
    assert (run.status(first), run.status(second)) == ("waiting", "waiting")
    assert run.counted(first) == UnrecordedRuns(STUCK_RUNS, NOW, "unprepared")
    assert unrun_events(run.traced.spans(SpanName.CHECK_SET)[0]) == [
        {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_VERDICT: "unprepared"}
        for scenario_id in (first, second)
    ]


async def test_a_failed_save_of_a_runs_results_records_none_and_notes_each_unsaved() -> None:
    run = start_run()
    first, second = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    run.store.refused = {first}
    before, held = len(run.changes()), run.scenarios.stored

    run.runs.fire("scenarios")
    await run.ended()

    unsaved = [e for e in run.set_span().events if e.name == SpanEventName.SCENARIO_UNSAVED]
    assert (run.status(first), run.status(second)) == ("waiting", "waiting")
    assert run.scenarios.stored == held
    assert run.changes()[before:] == []
    error = StorageFailed("disk full", "orbit.db", "disk full", StorageErrorKind.UNKNOWN)
    assert [dict(e.attributes or {}) for e in unsaved] == [
        {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.ERROR_MESSAGE: str(error)}
        for scenario_id in (first, second)
    ]


async def test_a_failed_save_of_a_runs_results_counts_each_scenario_unsaved_in_a_second() -> None:
    run = start_run()
    first, second = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    run.outcomes = {f"S{second}": StepKilled(MARKER)}
    run.store.failing_saves = 1

    run.runs.fire("scenarios")
    await run.ended()
    await quiet_within(1)

    unsaved = [e for e in run.set_span().events if e.name == SpanEventName.SCENARIO_UNSAVED]
    assert (run.status(first), run.status(second)) == ("waiting", "waiting")
    assert (run.counted(first), run.counted(second)) == (
        UnrecordedRuns(1, NOW, "unsaved"),
        UnrecordedRuns(1, NOW, "unsaved"),
    )
    assert unsaved == []
    assert len(run.firing.given) == 1


async def test_a_scenario_retired_after_its_run_started_fails_its_step_unstarted() -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    await run.scenarios.change(
        scenario_id, lambda s: replace(s, scenario=replace(s.scenario, status="retired"))
    )
    step = VerificationStep(f"S{scenario_id}", ("x",))
    assert run.sets is not None
    run.sets.use_sets((CheckSet(SCENARIO_SET, (step,), visibility="hidden"),))
    run.sets.run(SCENARIO_SET, "scenarios")
    await run.ended()

    assert run.ran == []
    assert run.status(scenario_id) == "retired"
    assert run.counted(scenario_id) is None


async def test_a_run_going_finishes_as_it_started_and_runs_once_more_with_those_ready_then() -> (
    None
):
    run = start_run()
    first = await run.add(SCENARIO)
    run.gate = asyncio.Event()
    run.runs.fire("scenarios")
    await eventually(lambda: run.ran)
    second = await run.add(SCENARIO, OTHER_FILES)

    assert run.runs.fire("scenarios") is True
    run.gate.set()
    await run.ended(2)

    assert run.ran == [f"S{first}", f"S{first}", f"S{second}"]


async def test_another_sets_steps_read_no_files() -> None:
    run = start_run()
    assert await run.runs.read_hidden_files("other", VerificationStep("x", ("x",))) == {}


@pytest.mark.parametrize("step", ["S9", "S1", "setup"])
async def test_files_of_a_scenario_unknown_or_retired_cant_be_read(step: str) -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    await run.scenarios.change(scenario_id, retire_scenario)

    with pytest.raises(HiddenFilesUnread):
        await run.runs.read_hidden_files("scenarios", VerificationStep(step, FILES.command))


async def test_a_step_of_no_run_fired_reads_no_files() -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    step = VerificationStep(f"S{scenario_id}", FILES.command)

    with pytest.raises(HiddenFilesUnread, match=f"No scenario S{scenario_id} to run is held"):
        await run.runs.read_hidden_files("scenarios", step)


async def test_files_the_store_cant_read_for_a_step_fail_it_unread() -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    run.store.unreadable = {scenario_id}

    step = VerificationStep(f"S{scenario_id}", FILES.command)

    with pytest.raises(HiddenFilesUnread, match=f"Couldn't read the scenario S{scenario_id}"):
        await run.runs.read_hidden_files("scenarios", step)


async def test_a_fired_run_reads_its_ready_scenarios_commands_in_one_read() -> None:
    run = start_run()
    first, second = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)

    run.runs.fire("scenarios")
    await run.ended()

    assert run.store.command_reads == [[first, second]]


async def test_a_failed_read_of_the_commands_is_noted_once_and_starts_no_run() -> None:
    run = start_run()
    first, _ = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    run.store.unreadable = {first}
    traced = Traced()

    with traced.telemetry.span(SpanName.CHECK_SET, {}):
        assert run.runs.fire("scenarios") is True
        await asyncio.wait_for(run.store.loaded.wait(), 5)
        await run.runs.close()
    traced.close()

    [span] = traced.spans(SpanName.CHECK_SET)
    unread = [
        dict(e.attributes or {}) for e in span.events if e.name == SpanEventName.SCENARIO_UNREAD
    ]
    assert unread == [
        {
            AttributeKey.SCENARIO_COUNT: 2,
            AttributeKey.ERROR_MESSAGE: f"Couldn't read the scenario S{first}",
        }
    ]
    assert (run.firing.fired, run.ran) == ([], [])


async def test_a_scenario_retired_while_its_command_is_read_is_left_out() -> None:
    run = start_run()
    first, second = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    run.store.load_gate = asyncio.Event()

    assert run.runs.fire("scenarios") is True
    await asyncio.wait_for(run.store.loading.wait(), 5)
    await run.scenarios.change(first, retire_scenario)
    run.store.load_gate.set()
    await run.ended()

    assert run.firing.list_given_steps() == [[f"S{second}"]]
    assert run.ran == [f"S{second}"]


async def test_a_scenario_disputed_while_its_command_is_read_is_left_out() -> None:
    run = start_run()
    first, second = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    run.store.load_gate = asyncio.Event()

    assert run.runs.fire("scenarios") is True
    await asyncio.wait_for(run.store.loading.wait(), 5)
    await run.scenarios.change(first, dispute_scenario)
    run.store.load_gate.set()
    await run.ended()

    assert run.firing.list_given_steps() == [[f"S{second}"]]
    assert run.ran == [f"S{second}"]


async def test_a_scenario_gone_from_the_store_while_its_command_is_read_is_left_out() -> None:
    run = start_run()
    first, second = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    run.store.load_gate = asyncio.Event()

    assert run.runs.fire("scenarios") is True
    await asyncio.wait_for(run.store.loading.wait(), 5)
    del run.store.scenarios[first]
    run.store.load_gate.set()
    await run.ended()

    assert run.firing.list_given_steps() == [[f"S{second}"]]
    assert run.ran == [f"S{second}"]


async def test_no_run_starts_when_set_runs_go_while_the_commands_are_read() -> None:
    run = start_run()
    await run.add(SCENARIO)
    run.store.load_gate = asyncio.Event()

    assert run.runs.fire("scenarios") is True
    await asyncio.wait_for(run.store.loading.wait(), 5)
    errors: list[object] = []
    asyncio.get_running_loop().set_exception_handler(lambda _, context: errors.append(context))
    run.sets = None
    run.store.load_gate.set()
    await asyncio.wait_for(run.store.loaded.wait(), 5)
    await run.runs.close()
    await asyncio.sleep(0)

    assert (run.firing.fired, errors) == ([], [])


async def test_closing_while_the_commands_are_read_starts_no_run() -> None:
    run = start_run()
    await run.add(SCENARIO)
    run.store.load_gate = asyncio.Event()

    assert run.runs.fire("scenarios") is True
    await asyncio.wait_for(run.store.loading.wait(), 5)
    await run.runs.close()
    run.store.load_gate.set()

    assert (run.ran, run.exits()) == ([], [])


async def test_another_sets_run_records_no_scenario() -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    other = CheckSet("other", (VerificationStep(f"S{scenario_id}", ("x",)),), visibility="hidden")

    await run.runs.hear(SetResult(other, "base", "x", verdicts=((f"S{scenario_id}", "passed"),)))

    assert run.status(scenario_id) == "waiting"


def unrecorded_events(span: ReadableSpan) -> list[dict[str, Any]]:
    return [
        dict(event.attributes or {})
        for event in span.events
        if event.name == SpanEventName.SCENARIO_UNRECORDED
    ]


def unrecorded(scenario_id: int, reason: str) -> dict[str, Any]:
    return {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_REASON: reason}


async def hold_first_step(run: ScenarioSetRun[SavingFails]) -> None:
    run.gate = asyncio.Event()
    assert run.runs.fire("scenarios") is True
    await eventually(lambda: len(run.ran) == 1)


async def test_a_step_whose_scenario_is_rewritten_before_it_starts_fails_unstarted() -> None:
    run = start_run()
    first, third = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    await hold_first_step(run)

    await run.scenarios.save_files(third, FILES)
    assert run.gate is not None
    run.gate.set()
    await run.ended()

    assert (run.ran, run.commands) == ([f"S{first}"], [FILES.command])
    assert [files for _, files in run.copies.hidden] == [FILES.files]
    assert (run.status(first), run.status(third)) == ("passing", "waiting")
    assert unrun_events(run.set_span())[-1] == {
        AttributeKey.SCENARIO_ID: third,
        AttributeKey.SCENARIO_VERDICT: "unprepared",
    }


async def test_a_step_whose_scenario_is_disputed_after_its_run_fired_fails_unstarted() -> None:
    run = start_run()
    first, third = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    await hold_first_step(run)

    await run.scenarios.change(third, dispute_scenario)
    with pytest.raises(HiddenFilesUnread, match=f"No scenario S{third} to run is held"):
        await run.runs.read_hidden_files("scenarios", VerificationStep(f"S{third}", FILES.command))
    assert run.gate is not None
    run.gate.set()
    await run.ended()

    assert run.ran == [f"S{first}"]
    assert (run.status(first), run.status(third)) == ("passing", "disputed")
    assert unrun_events(run.set_span())[-1] == {
        AttributeKey.SCENARIO_ID: third,
        AttributeKey.SCENARIO_VERDICT: "unprepared",
    }


async def test_a_verdict_on_a_scenario_edited_while_it_ran_is_not_recorded() -> None:
    run = start_run()
    first, third = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    await hold_first_step(run)
    assert run.gate is not None
    run.gate.set()
    run.gate = asyncio.Event()
    await eventually(lambda: len(run.ran) == 2)

    edited = await run.scenarios.change(
        third, lambda stored: edit_scenario(stored, "A new title", SCENARIO.sentence)
    )
    before = len(run.changes())
    run.gate.set()
    await run.ended()

    stored = run.scenarios.find(third)
    assert stored is not None and isinstance(edited, StoredScenario)
    assert (stored.scenario.approval, stored.scenario.status) == ("draft", "waiting")
    assert stored.scenario == replace(edited.scenario, unrecorded=UnrecordedRuns(1, NOW, "changed"))
    assert [(c.status, c.unrecorded) for c in run.changes()[before:] if c.scenario_id == third] == [
        ("waiting", UnrecordedRunsState(count=1, since=NOW, reason="changed"))
    ]
    assert run.status(first) == "passing"
    assert unrecorded_events(run.set_span()) == [unrecorded(third, "changed")]


async def test_a_run_fired_again_after_a_rewrite_drops_the_old_runs_verdict_and_runs_the_new() -> (
    None
):
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    await hold_first_step(run)

    await run.scenarios.save_files(scenario_id, OTHER_FILES)
    assert run.runs.fire("scenarios") is True
    assert run.gate is not None
    run.gate.set()
    await run.ended(2)

    assert run.commands == [FILES.command, OTHER_FILES.command]
    assert run.status(scenario_id) == "passing"
    assert [c.status for c in run.changes() if c.scenario_id == scenario_id][-1] == "passing"
    [old_run, _] = run.traced.spans(SpanName.CHECK_SET)
    assert unrecorded_events(old_run) == [unrecorded(scenario_id, "changed")]


async def test_a_queued_run_of_a_rewrite_keeps_the_run_going_from_its_unstarted_step() -> None:
    run = start_run()
    first, third = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    await hold_first_step(run)

    await run.scenarios.save_files(third, FILES)
    assert run.runs.fire("scenarios") is True
    assert run.gate is not None
    run.gate.set()
    await run.ended(2)

    assert run.ran == [f"S{first}", f"S{first}", f"S{third}"]
    assert run.commands[-1] == FILES.command
    assert (run.status(first), run.status(third)) == ("passing", "passing")


async def test_a_run_after_a_cancelled_one_of_the_same_steps_is_judged_on_its_own_versions() -> (
    None
):
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    await hold_first_step(run)
    assert run.firing.cancel("set-scenarios") is True
    await run.ended()

    await run.scenarios.change(
        scenario_id, lambda stored: edit_scenario(stored, "A new title", SCENARIO.sentence)
    )
    run.gate = None
    assert run.runs.fire("scenarios") is True
    await run.ended(2)

    assert run.status(scenario_id) == "passing"


async def test_a_scenarios_run_no_fire_made_records_nothing() -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    step = VerificationStep(f"S{scenario_id}", FILES.command)
    check_set = CheckSet(SCENARIO_SET, (step,), visibility="hidden")
    traced = Traced()

    with traced.telemetry.span(SpanName.CHECK_SET, {}):
        await run.runs.hear(SetResult(check_set, "base", "x", verdicts=((step.name, "passed"),)))
    traced.close()

    [span] = traced.spans(SpanName.CHECK_SET)
    assert run.status(scenario_id) == "waiting"
    assert unrecorded_events(span) == [unrecorded(scenario_id, "unfired")]


async def test_hearing_a_run_records_its_verdicts_without_loading_a_scenario() -> None:
    run = start_run()
    first, second = await run.add(SCENARIO), await run.add(SCENARIO, OTHER_FILES)
    run.outcomes[f"S{second}"] = StepFailed(MARKER, 1)

    assert run.runs.fire("scenarios") is True
    await run.ended(2)

    assert (run.status(first), run.status(second)) == ("passing", "failing")
    assert run.store.loads == [first, second, second]


async def test_a_status_or_approval_change_while_it_ran_still_records_its_verdict() -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    await hold_first_step(run)

    await run.scenarios.change(
        scenario_id,
        lambda stored: replace(stored, scenario=replace(stored.scenario, status="failing")),
    )
    await run.scenarios.change(scenario_id, approve_scenario)
    assert run.gate is not None
    run.gate.set()
    await run.ended()

    assert run.status(scenario_id) == "passing"
    assert unrecorded_events(run.set_span()) == []


async def test_a_verdict_whose_scenario_left_the_store_as_the_run_ends_is_not_recorded() -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    await hold_first_step(run)

    del run.store.scenarios[scenario_id]
    assert run.gate is not None
    run.gate.set()
    await run.ended()

    assert run.status(scenario_id) == "waiting"
    assert unrecorded_events(run.set_span()) == [unrecorded(scenario_id, "unknown")]


def hosted(steps: Steps, copies: FakeSpecCopies, store: FakeStore | None = None) -> WorkspaceHost:
    session, _, _ = session_for(
        claims_done,
        store=store or FakeStore(),
        verification=checking((LINT,), steps),
        tree=FakeTree(),
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR, copies),
    )
    return session


async def landed_task(session: WorkspaceHost) -> TaskState:
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    [state] = board(events)
    assert state.commit is not None
    return state


async def seed(session: WorkspaceHost, state: TaskState) -> StoredScenario:
    scenario = replace(SCENARIO, session_id=session._keeper.id, needs=(state.id,))
    return await add_written_scenario(session._scenarios, scenario, FILES)


async def test_a_hosts_run_of_many_scenarios_saves_once_publishes_each_and_notes_auto_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FakeStore()
    steps = Steps(True, True, True, True)
    session = hosted(steps, FakeSpecCopies(), store)
    state = await landed_task(session)
    seeded = [await seed(session, state) for _ in range(3)]
    noted: list[None] = []
    monkeypatch.setattr(session._autopilot, "note_scenarios", lambda: noted.append(None))
    writes = len(store.scenario_state_writes)

    assert session._scenario_runs.fire("scenarios") is True
    events = await events_until(session, agent_exited("set-scenarios"))
    await session.close()

    ids = [stored.id for stored in seeded]
    passed = [
        event.scenario_id
        for event in events
        if isinstance(event, ScenarioChanged) and event.status == "passing"
    ]
    assert store.scenario_state_writes[writes:] == [frozenset(ids)]
    assert passed == ids
    assert noted == [None]


async def test_a_hosts_scenario_run_mounts_a_seeded_scenarios_files_in_its_step() -> None:
    copies = FakeSpecCopies()
    steps = Steps(True, True)
    session = hosted(steps, copies)
    stored = await seed(session, await landed_task(session))

    assert session._scenario_runs.fire("scenarios") is True
    await events_until(session, agent_exited("set-scenarios"))
    found = session._scenarios.find(stored.id)
    await session.close()

    assert steps.runs == [LINT.name, f"S{stored.id}"]
    assert [files for _, files in copies.hidden] == [FILES.files]
    assert found is not None and found.scenario.status == "passing"


async def test_a_scenario_run_cut_short_by_closing_the_host_leaves_its_status() -> None:
    steps = Steps(True, True)
    session = hosted(steps, FakeSpecCopies())
    stored = await seed(session, await landed_task(session))
    steps.gate = asyncio.Event()

    session._scenario_runs.fire("scenarios")
    await eventually(lambda: len(steps.runs) == 2)
    await session.close()

    found = session._scenarios.find(stored.id)
    assert found is not None and found.scenario.status == "waiting"


async def test_a_hosts_approved_scenario_whose_step_cant_start_queues_its_writer() -> None:
    steps = Steps(True, StepFailed(f"no image {MARKER}"))
    session = hosted(steps, FakeSpecCopies())
    stored = await seed(session, await landed_task(session))
    await session._scenarios.change(stored.id, approve_scenario)

    assert session._scenario_runs.fire("scenarios") is True
    await events_until(session, agent_exited("set-scenarios"))
    writers = [state for state in session._board.tasks if state.task.role == SCENARIO_WRITER]
    await session.close()

    [writer] = writers
    assert writer.task.prompt.startswith(f"Repair hidden scenario S{stored.id}: ")
    assert MARKER not in writer.task.prompt


async def test_a_scenario_is_running_from_the_read_of_its_command_until_its_run_is_heard() -> None:
    run = start_run()
    scenario_id = await run.add(SCENARIO)
    run.store.load_gate = asyncio.Event()
    run.gate = asyncio.Event()
    assert run.runs.running == frozenset()

    run.runs.fire("scenarios")
    assert run.runs.running == {scenario_id}
    run.store.load_gate.set()
    await eventually(lambda: run.ran)
    assert run.runs.running == {scenario_id}
    run.gate.set()
    await run.ended()

    await eventually(lambda: run.runs.running == frozenset())


async def test_no_scenario_is_running_without_set_runs() -> None:
    run = start_run()
    await run.add(SCENARIO)
    run.sets = None
    assert run.runs.running == frozenset()
