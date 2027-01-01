import asyncio
from collections.abc import Mapping
from dataclasses import replace

import pytest

from orbit.agent.application.ports import StoreFailed
from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenario_judging import (
    NO_CODER_STOPPED,
    NO_WRITER_STOPPED,
    VERDICTS,
    ScenarioJudgement,
    word_scenario_fix,
)
from orbit.agent.domain.scenario_writing import REPAIRS_STOPPED
from orbit.agent.domain.scenarios import (
    ArbiterVerdict,
    LastRun,
    ScenarioFiles,
    ScenarioVerdict,
    StoredScenario,
    approve_scenario,
    record_scenario_run,
    wait_scenario,
)
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import (
    ARBITER,
    CODER,
    SCENARIO_FIX_ORIGIN,
    SCENARIO_WRITER,
    Notice,
    ScenarioVerdictState,
    TaskSpec,
    TaskState,
)
from orbit.tracing import AttributeKey, SpanEventName
from tests.agent_fakes import ROLES, FakeStore
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun

FILE_LINE = f"assert login(expired) == '{MARKER}'"
WRITTEN = ScenarioFiles({"test_login.py": f"def test_login():\n    {FILE_LINE}\n"}, ("pytest",))
FAILED = StepFailed(f"E   AssertionError: {MARKER} was let in", 1)
UNSTARTED = StepFailed(f"podman: no such image {MARKER}")
WORDS = "An expired token's login is let in; the login should be refused."
LATER_WORDS = "The login still lets an expired token in."
QUESTION = "Is a token expired at its expiry second, or only after it?"
JUDGING = "judging"


def disabled(role: str) -> dict[str, Role]:
    return {**ROLES, role: ROLES[role].model_copy(update={"enabled": False})}


async def failing[S: FakeStore](run: ScenarioSetRun[S], write_attempts: int = 0) -> None:
    scenario_id = await run.add(replace(SCENARIO, write_attempts=write_attempts), WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    await fail_confirmed(run, 2)


async def fail_confirmed[S: FakeStore](run: ScenarioSetRun[S], runs: int) -> None:
    run.outcomes = {"S1": FAILED}
    run.runs.fire("scenarios")
    await run.ended(runs)


async def judge[S: FakeStore](
    run: ScenarioSetRun[S], verdict: ArbiterVerdict, words: str = WORDS
) -> str:
    with run.traced.telemetry.span(JUDGING):
        reply = await run.judging.judge(ScenarioJudgement(1, verdict, words))
    return reply.text


def held[S: FakeStore](run: ScenarioSetRun[S]) -> StoredScenario:
    stored = run.scenarios.find(1)
    assert stored is not None
    return stored


def kept[S: FakeStore](run: ScenarioSetRun[S]) -> tuple[ScenarioVerdict | None, str | None]:
    scenario = held(run).scenario
    return scenario.verdict, scenario.stopped


def sent[S: FakeStore](
    run: ScenarioSetRun[S],
) -> tuple[ScenarioVerdictState | None, str | None]:
    last = run.changes()[-1]
    return last.verdict, last.stopped


def notices[S: FakeStore](run: ScenarioSetRun[S]) -> list[str]:
    return [event.message for event in run.events if isinstance(event, Notice)]


def count_told[S: FakeStore](run: ScenarioSetRun[S], opening: str) -> int:
    return sum(1 for message in notices(run) if message.startswith(opening))


def tasks_of[S: FakeStore](run: ScenarioSetRun[S], role: str) -> list[TaskState]:
    return [state for state in run.board.tasks if state.task.role == role]


def finish_all[S: FakeStore](run: ScenarioSetRun[S]) -> None:
    for state in run.board.tasks:
        if state.status == "pending":
            run.board.finish(state.id, "completed", SCENARIO.at)


@pytest.mark.parametrize("verdict", VERDICTS)
async def test_each_verdict_acted_on_is_kept_and_sent(verdict: ArbiterVerdict) -> None:
    run = ScenarioSetRun(FakeStore())
    await failing(run)

    assert await judge(run, verdict) == f"Judged S1: {verdict}."

    assert kept(run)[0] == ScenarioVerdict(verdict, WORDS)
    assert sent(run)[0] == ScenarioVerdictState(kind=verdict, words=WORDS)


@pytest.mark.parametrize("verdict", VERDICTS)
async def test_a_stale_judgement_keeps_no_verdict(verdict: ArbiterVerdict) -> None:
    run = ScenarioSetRun(FakeStore())
    await failing(run)
    await run.scenarios.change(1, lambda stored: record_scenario_run(stored, "passed"))

    reply = await judge(run, verdict)

    assert reply.startswith("S1 needs no verdict now")
    assert kept(run) == (None, None)


@pytest.mark.parametrize("verdict", VERDICTS)
async def test_a_refused_judgement_keeps_no_verdict_and_sends_none(verdict: ArbiterVerdict) -> None:
    run = ScenarioSetRun(FakeStore())
    await failing(run)
    changes = len(run.changes())

    await judge(run, verdict, f"It did this: {FILE_LINE}")

    assert kept(run) == (None, None)
    assert len(run.changes()) == changes


async def test_the_fixes_cap_keeps_why_orbit_stopped_and_tells_the_owner_once() -> None:
    run = ScenarioSetRun(FakeStore())
    run.fallback_fixes = 2
    await failing(run)
    for _ in range(2):
        await judge(run, "code")
        finish_all(run)
    told = len(notices(run))

    for _ in range(2):
        await judge(run, "code", LATER_WORDS)

    stopped = "Orbit stopped fixing it after 2 fixes."
    assert kept(run) == (ScenarioVerdict("code", LATER_WORDS), stopped)
    assert sent(run) == (ScenarioVerdictState(kind="code", words=LATER_WORDS), stopped)
    assert len(notices(run)[told:]) == 1
    assert (run.changes()[-1].fix_attempts, run.changes()[-1].fix_limit) == (2, 2)


async def test_no_coder_keeps_why_orbit_stopped_and_tells_the_owner_once() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = disabled(CODER)
    await failing(run)

    await judge(run, "code")
    await judge(run, "code")

    assert kept(run) == (ScenarioVerdict("code", WORDS), NO_CODER_STOPPED)
    assert sent(run)[1] == NO_CODER_STOPPED
    assert count_told(run, "S1 still fails, and no coder is enabled to fix it") == 1


async def test_no_writer_for_a_dispute_keeps_why_orbit_stopped_and_tells_the_owner_once() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = disabled(SCENARIO_WRITER)
    await failing(run)

    await judge(run, "scenario")
    await judge(run, "scenario")

    assert kept(run) == (ScenarioVerdict("scenario", WORDS), NO_WRITER_STOPPED)
    assert sent(run)[1] == NO_WRITER_STOPPED
    assert count_told(run, "The arbiter found S1 wrong, and no scenario writer is enabled") == 1


async def test_the_repairs_cap_keeps_why_orbit_stopped_and_tells_the_owner_once() -> None:
    run = ScenarioSetRun(FakeStore())
    await failing(run, write_attempts=3)

    await judge(run, "scenario")

    assert kept(run) == (ScenarioVerdict("scenario", WORDS), REPAIRS_STOPPED)
    assert sent(run)[1] == REPAIRS_STOPPED
    assert tasks_of(run, SCENARIO_WRITER) == []
    assert count_told(run, "S1 couldn't run after 3 tries to write it") == 1


async def test_the_arbiters_cap_keeps_why_orbit_stopped_and_tells_the_owner_once() -> None:
    run = ScenarioSetRun(FakeStore())
    run.fallback_fixes = 0
    await failing(run)
    for runs in (4, 6, 8):
        finish_all(run)
        await run.scenarios.change(1, wait_scenario)
        await fail_confirmed(run, runs)

    assert len(tasks_of(run, ARBITER)) == 2
    assert kept(run) == (None, "Orbit stopped judging it after 2 arbiters.")
    assert sent(run)[1] == "Orbit stopped judging it after 2 arbiters."
    assert count_told(run, "S1 still fails after 2 arbiters") == 1


@pytest.mark.parametrize(
    ("role", "verdict", "stopped"),
    [(CODER, "code", NO_CODER_STOPPED), (SCENARIO_WRITER, "scenario", NO_WRITER_STOPPED)],
    ids=["no coder", "no writer"],
)
async def test_a_rerun_that_queues_no_arbiter_keeps_why_orbit_stopped(
    role: str, verdict: ArbiterVerdict, stopped: str
) -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = disabled(role)
    await failing(run)
    await judge(run, verdict)

    await run.scenarios.change(1, wait_scenario)
    await fail_confirmed(run, 4)

    assert len(tasks_of(run, ARBITER)) == 1
    assert kept(run)[1] == stopped
    assert sent(run)[1] == stopped


async def test_a_run_that_couldnt_start_at_the_repairs_cap_keeps_why_orbit_stopped() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await run.add(replace(SCENARIO, write_attempts=3), WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    run.outcomes = {"S1": UNSTARTED}
    run.runs.fire("scenarios")
    await run.ended(1)
    assert kept(run)[1] == REPAIRS_STOPPED
    changes = len(run.changes())

    run.runs.fire("scenarios")
    await run.ended(2)

    assert kept(run)[1] == REPAIRS_STOPPED
    assert {change.stopped for change in run.changes()[changes:]} <= {REPAIRS_STOPPED}
    assert tasks_of(run, SCENARIO_WRITER) == []


async def test_a_pass_clears_the_verdict_and_why_orbit_stopped() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = disabled(CODER)
    await failing(run)
    await judge(run, "code")

    run.outcomes = {}
    run.runs.fire("scenarios")
    await run.ended(3)

    assert kept(run) == (None, None)
    assert sent(run) == (None, None)


async def test_queuing_an_arbiter_clears_why_orbit_stopped_and_keeps_the_verdict() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = disabled(CODER)
    await failing(run)
    await judge(run, "code")
    finish_all(run)
    run.roles = ROLES

    await run.judging.queue_arbiter(held(run))

    assert [state.status for state in tasks_of(run, ARBITER)] == ["completed", "pending"]
    assert kept(run) == (ScenarioVerdict("code", WORDS), None)
    assert sent(run) == (ScenarioVerdictState(kind="code", words=WORDS), None)


async def test_queuing_a_fix_clears_why_orbit_stopped_and_keeps_the_new_verdict() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = disabled(CODER)
    await failing(run)
    await judge(run, "code")
    run.roles = ROLES

    await judge(run, "code", LATER_WORDS)

    assert len(tasks_of(run, CODER)) == 1
    assert kept(run) == (ScenarioVerdict("code", LATER_WORDS), None)


async def test_queuing_a_repair_clears_why_orbit_stopped_and_keeps_the_verdict() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = disabled(SCENARIO_WRITER)
    await failing(run)
    await judge(run, "scenario")
    run.roles = ROLES

    await judge(run, "scenario")

    assert len(tasks_of(run, SCENARIO_WRITER)) == 1
    assert kept(run) == (ScenarioVerdict("scenario", WORDS), None)


async def test_the_owners_answer_clears_why_orbit_stopped_and_keeps_the_verdict() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = disabled(CODER)
    await failing(run)
    await judge(run, "code")
    assert kept(run)[1] == NO_CODER_STOPPED
    await judge(run, "unclear", QUESTION)
    finish_all(run)

    assert await run.judging.answer(1, "Only after it.", ROLES[ARBITER]) is None

    assert kept(run) == (ScenarioVerdict("unclear", QUESTION), None)
    assert sent(run)[1] is None
    assert [state.status for state in tasks_of(run, ARBITER)][-1] == "pending"


class GatedOutputsStore(FakeStore):
    """A store whose saving of outputs waits for :attr:`gate`, open at first, holding the
    scenarios' changes."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.gate.set()

    async def save_scenario_outputs(self, outputs: Mapping[int, LastRun | None]) -> int:
        await self.gate.wait()
        return await super().save_scenario_outputs(outputs)


async def test_a_held_verdict_gone_stale_as_it_waits_to_be_kept_keeps_and_tells_nothing() -> None:
    store = GatedOutputsStore()
    run = ScenarioSetRun(store)
    run.roles = disabled(CODER)
    await failing(run)
    store.gate.clear()
    held_outputs = asyncio.create_task(run.scenarios.save_outputs({1: None}))
    judging = asyncio.create_task(judge(run, "code"))
    await quiet_within(1)
    fix = TaskSpec(prompt=word_scenario_fix(held(run), WORDS, ()), role=CODER)
    run.board.add_triggered(fix, SCENARIO_FIX_ORIGIN)

    store.gate.set()
    await held_outputs
    reply = await judging

    assert reply.startswith("S1 needs no verdict now")
    assert kept(run) == (None, None)
    assert count_told(run, "S1 still fails, and no coder is enabled to fix it") == 0


class StopsUnsaved(FakeStore):
    """A store whose saves of a scenario Orbit has stopped on fail."""

    async def update_scenario(self, stored: StoredScenario) -> bool:
        if stored.scenario.stopped is not None:
            raise StoreFailed("disk full")
        return await super().update_scenario(stored)


async def test_a_save_of_why_orbit_stopped_that_fails_is_noted_and_the_notice_still_goes_out() -> (
    None
):
    run = ScenarioSetRun(StopsUnsaved())
    run.roles = disabled(CODER)
    await failing(run)

    reply = await judge(run, "code")

    [span] = run.traced.spans(JUDGING)
    [event] = [event for event in span.events if event.name == SpanEventName.SCENARIO_UNSAVED]
    assert dict(event.attributes or {}) == {
        AttributeKey.SCENARIO_ID: 1,
        AttributeKey.ERROR_MESSAGE: "disk full",
    }
    assert reply == "Judged S1: code."
    assert kept(run) == (ScenarioVerdict("code", WORDS), None)
    assert count_told(run, "S1 still fails, and no coder is enabled to fix it") == 1


async def test_no_test_text_reaches_the_verdict_or_why_orbit_stopped() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = disabled(CODER)
    await failing(run)

    await judge(run, "code")

    assert [event for event in run.changes() if MARKER in event.model_dump_json()] == []
