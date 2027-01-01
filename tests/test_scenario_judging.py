import asyncio
from collections.abc import Awaitable, Callable, Mapping

import pytest

from orbit.agent.application.ports import ReadFailed, StoreFailed
from orbit.agent.domain.scenario_judging import (
    QUOTED,
    VERDICTS,
    ArbiterVerdict,
    ScenarioJudgement,
    word_fix_capped,
    word_scenario_fix,
)
from orbit.agent.domain.scenario_writing import word_disputed_repair
from orbit.agent.domain.scenarios import (
    LastRun,
    LoadedScenario,
    ScenarioFiles,
    StoredScenario,
    approve_scenario,
    record_scenario_run,
    retire_scenario,
    wait_scenario,
)
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import (
    ARBITER,
    CODER,
    SCENARIO_FIX_ORIGIN,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    Notice,
    TaskSpec,
    TaskState,
)
from orbit.tracing import AttributeKey, SpanEventName
from tests.agent_fakes import ROLES, FakeStore
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun

FILE_LINE = f"assert login(expired) == '{MARKER}'"
WRITTEN = ScenarioFiles({"test_login.py": f"def test_login():\n    {FILE_LINE}\n"}, ("pytest",))
OUTPUT_LINE = f"E   AssertionError: {MARKER} was let in"
FAILED = StepFailed(OUTPUT_LINE, 1)
JUDGING = "judging"
WORDS = "An expired token's login is let in; the login should be refused."


async def add_approved[S: FakeStore](run: ScenarioSetRun[S]) -> int:
    scenario_id = await run.add(SCENARIO, WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    return scenario_id


async def fail_confirmed[S: FakeStore](run: ScenarioSetRun[S], runs: int) -> None:
    run.outcomes = {"S1": FAILED}
    run.runs.fire("scenarios")
    await run.ended(runs)


def tasks_of[S: FakeStore](run: ScenarioSetRun[S], role: str) -> list[TaskState]:
    return [state for state in run.board.tasks if state.task.role == role]


def notices[S: FakeStore](run: ScenarioSetRun[S]) -> list[str]:
    return [event.message for event in run.events if isinstance(event, Notice)]


def finish[S: FakeStore](run: ScenarioSetRun[S], state: TaskState) -> TaskState:
    run.board.finish(state.id, "completed", SCENARIO.at)
    return run.board.get(state.id)


async def judge[S: FakeStore](
    run: ScenarioSetRun[S], verdict: ArbiterVerdict, words: str = WORDS
) -> str:
    with run.traced.telemetry.span(JUDGING):
        reply = await run.judging.judge(ScenarioJudgement(1, verdict, words))
    return reply.text


def assert_no_marker_leaves[S: FakeStore](run: ScenarioSetRun[S]) -> None:
    assert [event for event in run.events if MARKER in repr(event)] == []
    assert [state for state in run.board.tasks if MARKER in state.task.prompt] == []
    assert marked_spans(run) == []


def marked_spans[S: FakeStore](run: ScenarioSetRun[S]) -> list[str]:
    run.traced.close()
    spans = run.traced.exporter.get_finished_spans()
    return [span.name for span in spans if MARKER in span.to_json()]


async def test_a_confirmed_failure_of_an_approved_scenario_queues_one_arbiter() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)

    await fail_confirmed(run, 2)
    await run.judging.hear_confirmed([1])

    [arbiter] = tasks_of(run, ARBITER)
    assert (arbiter.origin, arbiter.status, arbiter.scenarios) == (SCENARIO_ORIGIN, "pending", (1,))
    assert arbiter.task.prompt.startswith("Judge hidden scenario S1: A late login is refused\n")
    assert SCENARIO.sentence in arbiter.task.prompt
    assert_no_marker_leaves(run)


async def test_a_drafts_confirmed_failure_queues_no_arbiter() -> None:
    run = ScenarioSetRun(FakeStore())
    await run.add(SCENARIO, WRITTEN)

    await fail_confirmed(run, 2)

    assert run.status(1) == "failing"
    assert tasks_of(run, ARBITER) == []


async def test_approving_a_failing_scenario_queues_an_arbiter_and_a_passing_one_none() -> None:
    run = ScenarioSetRun(FakeStore())
    await run.add(SCENARIO, WRITTEN)
    passing = await run.add(SCENARIO, WRITTEN)
    run.outcomes = {"S1": FAILED}
    run.runs.fire("scenarios")
    await run.ended(2)

    for scenario_id in (1, passing):
        approved = await run.scenarios.change(scenario_id, approve_scenario)
        assert isinstance(approved, StoredScenario)
        await run.judging.queue_arbiter(approved)

    assert [state.task.prompt.splitlines()[0] for state in tasks_of(run, ARBITER)] == [
        "Judge hidden scenario S1: A late login is refused"
    ]


async def test_no_arbiter_is_queued_with_the_role_disabled() -> None:
    run = ScenarioSetRun(FakeStore())
    roles = {**ROLES, ARBITER: ROLES[ARBITER].model_copy(update={"enabled": False})}
    run.roles = roles
    await add_approved(run)

    await fail_confirmed(run, 2)

    assert tasks_of(run, ARBITER) == []


async def test_judging_the_code_wrong_queues_one_fix_by_behaviour_and_counts_it() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await fail_confirmed(run, 2)

    reply = await judge(run, "code")

    [fix] = tasks_of(run, CODER)
    assert reply == "Judged S1: code."
    assert (fix.origin, fix.status, fix.scenarios) == (SCENARIO_FIX_ORIGIN, "pending", (1,))
    assert fix.task.prompt.startswith("Make S1's behaviour hold: A late login is refused\n")
    assert SCENARIO.sentence in fix.task.prompt
    assert WORDS in fix.task.prompt
    stored = run.scenarios.find(1)
    assert stored is not None and stored.scenario.fix_attempts == 1
    assert_no_marker_leaves(run)


async def test_a_fix_past_the_setting_queues_nothing_and_tells_the_owner_once() -> None:
    run = ScenarioSetRun(FakeStore())
    run.fallback_fixes = 2
    await add_approved(run)
    await fail_confirmed(run, 2)
    for _ in range(2):
        assert await judge(run, "code") == "Judged S1: code."
        [fix, *_] = [state for state in tasks_of(run, CODER) if state.status == "pending"]
        finish(run, fix)
    fixes = len(tasks_of(run, CODER))
    told = len(notices(run))

    for _ in range(2):
        assert await judge(run, "code") == "Judged S1: code."

    stored = run.scenarios.find(1)
    assert stored is not None
    assert (fixes, len(tasks_of(run, CODER)), stored.scenario.fix_attempts) == (2, 2, 2)
    assert notices(run)[told:] == [word_fix_capped(stored)]
    assert notices(run)[told:] == [
        f"S1 still fails after 2 fixes, so Orbit has stopped fixing it: {SCENARIO.sentence}"
    ]


async def test_a_fix_with_the_coder_disabled_queues_and_counts_nothing() -> None:
    run = ScenarioSetRun(FakeStore())
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"enabled": False})}
    run.roles = roles
    await add_approved(run)
    await fail_confirmed(run, 2)

    assert await judge(run, "code") == "Judged S1: code."

    stored = run.scenarios.find(1)
    assert stored is not None and stored.scenario.fix_attempts == 0
    assert tasks_of(run, CODER) == []


async def test_judging_the_scenario_wrong_disputes_it_and_queues_its_writer_with_the_words() -> (
    None
):
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await fail_confirmed(run, 2)

    reply = await judge(run, "scenario", "It calls a helper outside the declared interface.")

    [writer] = tasks_of(run, SCENARIO_WRITER)
    stored = run.scenarios.find(1)
    assert stored is not None
    assert reply == "Judged S1: scenario."
    assert stored.scenario.status == "disputed"
    assert writer.task.prompt == word_disputed_repair(
        stored, "It calls a helper outside the declared interface."
    )
    assert "The arbiter found the scenario wrong: It calls a helper" in writer.task.prompt
    assert (run.runs.fire("scenarios"), run.runs.count_ready()) == (False, 0)
    assert_no_marker_leaves(run)


async def test_words_repeating_a_file_or_output_line_are_refused_and_nothing_is_queued() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await fail_confirmed(run, 2)
    before = run.board.tasks

    replies = [
        await judge(run, verdict, f"It did this: {line}")
        for verdict in VERDICTS
        for line in (FILE_LINE, OUTPUT_LINE)
    ]

    stored = run.scenarios.find(1)
    assert stored is not None
    assert replies == [QUOTED] * 2 * len(VERDICTS)
    assert run.board.tasks == before
    assert (stored.scenario.status, stored.scenario.fix_attempts) == ("failing", 0)


async def test_words_reusing_only_the_sentence_are_taken() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await fail_confirmed(run, 2)

    reply = await judge(run, "code", f"It breaks: {SCENARIO.sentence}")

    assert reply == "Judged S1: code."
    assert len(tasks_of(run, CODER)) == 1


async def test_judging_an_unknown_or_retired_scenario_is_refused() -> None:
    run = ScenarioSetRun(FakeStore())
    unknown = await judge(run, "code")
    await add_approved(run)
    await run.scenarios.change(1, retire_scenario)

    retired = await judge(run, "scenario")

    assert (unknown, retired) == ("No scenario S1.", "Scenario S1 is retired.")
    assert run.board.tasks == ()


class UnreadableStore(FakeStore):
    async def load_scenario(self, scenario_id: int) -> LoadedScenario | None:
        raise ReadFailed("disk gone")


class UnsavableStore(FakeStore):
    def __init__(self) -> None:
        super().__init__()
        self.failing = False

    async def update_scenario(self, stored: StoredScenario) -> bool:
        if self.failing:
            raise StoreFailed("disk full")
        return await super().update_scenario(stored)


async def test_a_scenario_the_store_cant_read_is_refused_naming_it() -> None:
    run = ScenarioSetRun(UnreadableStore())
    await add_approved(run)

    assert await judge(run, "code") == "Orbit couldn't read S1: disk gone"
    assert run.board.tasks == ()


async def test_a_judgement_the_store_cant_save_is_refused_and_queues_nothing() -> None:
    store = UnsavableStore()
    run = ScenarioSetRun(store)
    await add_approved(run)
    await fail_confirmed(run, 2)
    before = run.board.tasks
    store.failing = True

    replies = [await judge(run, "code"), await judge(run, "scenario")]

    assert replies == ["Orbit couldn't save S1: disk full"] * 2
    assert run.board.tasks == before


async def test_a_pending_fix_holds_back_the_arbiter_and_its_landing_lets_a_new_one_judge() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await fail_confirmed(run, 2)
    [arbiter] = tasks_of(run, ARBITER)
    await judge(run, "code")
    finish(run, arbiter)
    [fix] = tasks_of(run, CODER)

    await run.scenarios.change(1, wait_scenario)
    await fail_confirmed(run, 4)
    held_back = len(tasks_of(run, ARBITER))
    await run.judging.hear_landed(finish(run, fix))
    reopened = run.status(1)
    await fail_confirmed(run, 6)

    assert (held_back, reopened) == (1, "waiting")
    assert run.confirmed == [(1,), (1,), (1,)]
    assert [state.status for state in tasks_of(run, ARBITER)] == ["completed", "pending"]
    assert_no_marker_leaves(run)


async def test_a_pending_arbiter_holds_back_another_on_a_later_failing_run() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await fail_confirmed(run, 2)

    await fail_confirmed(run, 3)

    assert [state.status for state in tasks_of(run, ARBITER)] == ["pending"]


async def test_a_landing_that_fixes_no_scenario_changes_none() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await fail_confirmed(run, 2)
    [arbiter] = tasks_of(run, ARBITER)

    await run.judging.hear_landed(finish(run, arbiter))

    assert run.status(1) == "failing"


async def test_a_landed_fix_the_store_cant_reopen_is_noted_and_left_failing() -> None:
    store = UnsavableStore()
    run = ScenarioSetRun(store)
    await add_approved(run)
    await fail_confirmed(run, 2)
    await judge(run, "code")
    [fix] = tasks_of(run, CODER)
    store.failing = True

    with run.traced.telemetry.span("landing"):
        await run.judging.hear_landed(finish(run, fix))

    [span] = run.traced.spans("landing")
    assert [event.name for event in span.events] == [SpanEventName.SCENARIO_UNSAVED]
    assert dict(span.events[0].attributes or {}) == {
        AttributeKey.SCENARIO_ID: 1,
        AttributeKey.ERROR_MESSAGE: "disk full",
    }
    assert run.status(1) == "failing"


async def test_each_judgements_span_records_the_scenario_and_outcome() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await fail_confirmed(run, 2)

    await judge(run, "code", f"It did this: {FILE_LINE}")
    await judge(run, "code")
    await judge(run, "code")

    outcomes = [
        (span.attributes or {}).get(AttributeKey.SCENARIO_OUTCOME)
        for span in run.traced.spans(JUDGING)
    ]
    assert outcomes == ["refused", "judged", "stale"]


class RetiringStore(FakeStore):
    """A store that runs :attr:`meanwhile` once it has read a scenario, before giving it."""

    def __init__(self) -> None:
        super().__init__()
        self.meanwhile: Callable[[], Awaitable[object]] | None = None

    async def load_scenario(self, scenario_id: int) -> LoadedScenario | None:
        loaded = await super().load_scenario(scenario_id)
        if self.meanwhile is not None:
            await self.meanwhile()
        return loaded


@pytest.mark.parametrize("verdict", VERDICTS)
async def test_a_scenario_retired_as_its_judgement_is_read_is_refused_acting_on_nothing(
    verdict: ArbiterVerdict,
) -> None:
    store = RetiringStore()
    run = ScenarioSetRun(store)
    await add_approved(run)
    await fail_confirmed(run, 2)
    before = run.board.tasks

    async def retire() -> object:
        return await run.scenarios.change(1, retire_scenario)

    store.meanwhile = retire

    reply = await judge(run, verdict)

    stored = run.scenarios.find(1)
    assert reply == "Scenario S1 is retired."
    assert stored is not None
    assert (stored.scenario.status, stored.scenario.fix_attempts) == ("retired", 0)
    assert run.board.tasks == before


async def test_a_confirmed_failure_of_a_scenario_no_longer_held_queues_nothing() -> None:
    run = ScenarioSetRun(FakeStore())

    await run.judging.hear_confirmed([7])

    assert run.board.tasks == ()


@pytest.mark.parametrize("verdict", VERDICTS)
async def test_a_verdict_on_a_scenario_passing_since_its_arbiter_acts_on_nothing(
    verdict: ArbiterVerdict,
) -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await fail_confirmed(run, 2)
    run.outcomes = {}
    run.runs.fire("scenarios")
    await run.ended(3)
    before = run.board.tasks

    reply = await judge(run, verdict)

    stored = run.scenarios.find(1)
    assert stored is not None
    assert reply == "S1 needs no verdict now: it isn't failing, or a fix for it is going."
    assert (stored.scenario.status, stored.scenario.fix_attempts) == ("passing", 0)
    assert run.board.tasks == before


@pytest.mark.parametrize("verdict", VERDICTS)
async def test_a_verdict_while_a_fix_is_going_queues_no_second_fix_nor_dispute(
    verdict: ArbiterVerdict,
) -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await fail_confirmed(run, 2)
    await judge(run, "code")
    before = run.board.tasks

    reply = await judge(run, verdict)

    stored = run.scenarios.find(1)
    assert stored is not None
    assert reply.startswith("S1 needs no verdict now")
    assert (stored.scenario.status, stored.scenario.fix_attempts) == ("failing", 1)
    assert run.board.tasks == before


class GatedOutputsStore(FakeStore):
    """A store whose saving of outputs waits for :attr:`gate` while it's set, holding the
    scenarios' changes."""

    def __init__(self) -> None:
        super().__init__()
        self.gate: asyncio.Event | None = None

    async def save_scenario_outputs(self, outputs: Mapping[int, LastRun | None]) -> int:
        if self.gate is not None:
            await self.gate.wait()
        return await super().save_scenario_outputs(outputs)


@pytest.mark.parametrize("verdict", VERDICTS)
async def test_a_fix_queued_as_a_verdict_waits_to_change_its_scenario_leaves_it_stale(
    verdict: ArbiterVerdict,
) -> None:
    store = GatedOutputsStore()
    run = ScenarioSetRun(store)
    await add_approved(run)
    await fail_confirmed(run, 2)
    gate = asyncio.Event()
    store.gate = gate
    held = asyncio.create_task(run.scenarios.save_outputs({1: None}))
    judging = asyncio.create_task(judge(run, verdict))
    await quiet_within(1)
    assert not judging.done()
    stored = run.scenarios.find(1)
    assert stored is not None
    fix = TaskSpec(prompt=word_scenario_fix(stored, WORDS, ()), role=CODER)
    run.board.add_triggered(fix, SCENARIO_FIX_ORIGIN)
    before = run.board.tasks

    gate.set()
    await held
    reply = await judging

    judged = run.scenarios.find(1)
    assert judged is not None
    assert reply.startswith("S1 needs no verdict now")
    assert (judged.scenario.status, judged.scenario.fix_attempts) == ("failing", 0)
    assert run.board.tasks == before


def record_passed(stored: StoredScenario) -> StoredScenario:
    return record_scenario_run(stored, "passed")


@pytest.mark.parametrize("verdict", VERDICTS)
async def test_a_scenario_passing_as_its_judgement_is_read_is_left_as_it_is(
    verdict: ArbiterVerdict,
) -> None:
    store = RetiringStore()
    run = ScenarioSetRun(store)
    await add_approved(run)
    await fail_confirmed(run, 2)
    before = run.board.tasks

    async def pass_it() -> object:
        return await run.scenarios.change(1, record_passed)

    store.meanwhile = pass_it

    reply = await judge(run, verdict)

    stored = run.scenarios.find(1)
    assert stored is not None
    assert reply.startswith("S1 needs no verdict now")
    assert (stored.scenario.status, stored.scenario.fix_attempts) == ("passing", 0)
    assert run.board.tasks == before


async def test_a_verdict_on_a_capped_scenario_since_passing_tells_the_owner_nothing() -> None:
    run = ScenarioSetRun(FakeStore())
    run.fallback_fixes = 0
    await add_approved(run)
    await fail_confirmed(run, 2)
    run.outcomes = {}
    run.runs.fire("scenarios")
    await run.ended(3)
    told = len(notices(run))

    reply = await judge(run, "code")

    assert reply.startswith("S1 needs no verdict now")
    assert notices(run)[told:] == []


async def judge_traced[S: FakeStore](
    run: ScenarioSetRun[S], words: str = WORDS
) -> tuple[str, bool, object]:
    with run.traced.telemetry.span(JUDGING):
        reply = await run.judging.judge(ScenarioJudgement(1, "code", words))
    [span] = run.traced.spans(JUDGING)
    return reply.text, reply.is_error, (span.attributes or {}).get(AttributeKey.SCENARIO_OUTCOME)


async def test_judging_an_unknown_scenario_replies_an_error_recorded_unknown() -> None:
    run = ScenarioSetRun(FakeStore())
    assert await judge_traced(run) == ("No scenario S1.", True, "unknown")


async def test_judging_a_scenario_the_store_cant_read_replies_an_error_recorded_unread() -> None:
    run = ScenarioSetRun(UnreadableStore())
    await add_approved(run)
    assert await judge_traced(run) == ("Orbit couldn't read S1: disk gone", True, "unread")


async def test_a_judgement_the_store_cant_save_replies_an_error_recorded_unsaved() -> None:
    store = UnsavableStore()
    run = ScenarioSetRun(store)
    await add_approved(run)
    await fail_confirmed(run, 2)
    store.failing = True
    assert await judge_traced(run) == ("Orbit couldn't save S1: disk full", True, "unsaved")


async def test_judging_a_retired_scenario_replies_an_error_recorded_refused() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await run.scenarios.change(1, retire_scenario)
    assert await judge_traced(run) == ("Scenario S1 is retired.", True, "refused")


async def test_words_quoting_a_file_reply_an_error_recorded_refused() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_approved(run)
    await fail_confirmed(run, 2)
    judged = await judge_traced(run, f"It did this: {FILE_LINE}")
    assert judged == (QUOTED, True, "refused")
