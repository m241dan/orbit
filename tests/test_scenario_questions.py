import asyncio
from dataclasses import replace

import pytest
from pydantic import ValidationError

from orbit.agent.application.ports import StorageFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.roles import disabled_note
from orbit.agent.domain.scenario_judging import QUOTED, ScenarioJudgement
from orbit.agent.domain.scenarios import (
    ScenarioFiles,
    ScenarioRefused,
    StoredScenario,
    approve_scenario,
    ask_owner,
    retire_scenario,
)
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import (
    ARBITER,
    CODER,
    INTERNAL,
    INVALID,
    NOT_ACTIVE,
    NOT_CONFIGURED,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    AnswerScenario,
    CommandAccepted,
    CommandRefused,
    Event,
    Notice,
    ScenarioChanged,
    TaskState,
)
from orbit.protocol.commands import MAX_SCENARIO_ANSWER_CHARACTERS
from tests.agent_fakes import ROLES, FakeStore, Ticks, host_for
from tests.attach_fakes import OPEN, outcome, stored, viewing
from tests.attach_fakes import workspace as host_over
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun
from tests.waiting import eventually

QUESTION = (
    "The code takes a token as expired after its expiry second, the scenario at that second."
    " Which does the owner mean?"
)
ANSWER = "At that second."
WRITTEN = ScenarioFiles(
    {"test_login.py": f"def test_login():\n    assert login(expired) == '{MARKER}'\n"},
    ("pytest",),
)
FAILED = StepFailed(f"E   AssertionError: {MARKER} was let in", 1)
OPEN_SCENARIO = replace(SCENARIO, session_id=OPEN, approval="approved")


async def failing_judged[S: FakeStore](run: ScenarioSetRun[S]) -> None:
    scenario_id = await run.add(SCENARIO, WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    run.outcomes = {"S1": FAILED}
    run.runs.fire("scenarios")
    await run.ended(2)


async def asked[S: FakeStore](run: ScenarioSetRun[S]) -> str:
    await failing_judged(run)
    reply = await run.judging.judge(ScenarioJudgement(1, "unclear", QUESTION))
    return reply.text


def tasks_of[S: FakeStore](run: ScenarioSetRun[S], role: str) -> list[TaskState]:
    return [state for state in run.board.tasks if state.task.role == role]


def held[S: FakeStore](run: ScenarioSetRun[S]) -> StoredScenario:
    found = run.scenarios.find(1)
    assert found is not None
    return found


async def test_an_unclear_verdict_disputes_the_scenario_with_its_question_and_queues_no_fix() -> (
    None
):
    run = ScenarioSetRun(FakeStore())
    reply = await asked(run)

    assert reply == "Judged S1: unclear."
    assert (held(run).scenario.status, held(run).scenario.question) == ("disputed", QUESTION)
    assert [change.question for change in run.changes() if change.question is not None] == [
        QUESTION
    ]
    assert tasks_of(run, CODER) == []
    assert tasks_of(run, SCENARIO_WRITER) == []
    assert held(run).scenario.fix_attempts == 0


async def test_an_unclear_verdict_tells_the_owner_why_the_scenario_waits() -> None:
    run = ScenarioSetRun(FakeStore())
    await asked(run)

    notices = [event.message for event in run.events if isinstance(event, Notice)]
    assert notices[-1:] == [f"S1 waits for your answer, as its requirement is unclear: {QUESTION}"]


async def test_a_question_repeating_the_scenarios_files_is_refused_changing_nothing() -> None:
    run = ScenarioSetRun(FakeStore())
    await failing_judged(run)
    quoting = f"Should assert login(expired) == '{MARKER}' hold?"

    reply = await run.judging.judge(ScenarioJudgement(1, "unclear", quoting))

    assert (reply.text, reply.is_error) == (QUOTED, True)
    assert (held(run).scenario.status, held(run).scenario.question) == ("failing", None)


async def test_a_scenario_waiting_on_its_question_isnt_run_nor_judged_again() -> None:
    run = ScenarioSetRun(FakeStore())
    await asked(run)
    arbiters = len(tasks_of(run, ARBITER))

    run.runs.fire("scenarios")
    await run.judging.hear_confirmed([1])
    await run.judging.queue_arbiter(held(run))

    assert len(tasks_of(run, ARBITER)) == arbiters
    assert held(run).scenario.status == "disputed"


async def test_an_answer_leaves_the_scenario_failing_and_queues_an_arbiter_with_it() -> None:
    run = ScenarioSetRun(FakeStore())
    await asked(run)
    arbiters = len(tasks_of(run, ARBITER))

    assert await run.judging.answer(1, ANSWER, ROLES[ARBITER]) is None

    assert (held(run).scenario.status, held(run).scenario.question) == ("failing", None)
    [*_, arbiter] = tasks_of(run, ARBITER)
    assert len(tasks_of(run, ARBITER)) == arbiters + 1
    assert (arbiter.origin, arbiter.status, arbiter.scenarios) == (SCENARIO_ORIGIN, "pending", (1,))
    assert arbiter.task.prompt.startswith("Judge hidden scenario S1: A late login is refused\n")
    assert arbiter.task.prompt.endswith(f'The owner answered your question "{QUESTION}": {ANSWER}')
    assert run.changes()[-1].question is None


async def test_an_answer_never_reaches_a_coders_prompt() -> None:
    run = ScenarioSetRun(FakeStore())
    await asked(run)
    await run.judging.answer(1, ANSWER, ROLES[ARBITER])

    await run.judging.judge(ScenarioJudgement(1, "code", "An expired login is let in."))

    [fix] = tasks_of(run, CODER)
    assert (QUESTION in fix.task.prompt, ANSWER in fix.task.prompt) == (False, False)


async def test_an_answer_with_no_question_waiting_is_refused_queueing_nothing() -> None:
    run = ScenarioSetRun(FakeStore())
    await failing_judged(run)
    arbiters = len(tasks_of(run, ARBITER))

    refused = await run.judging.answer(1, ANSWER, ROLES[ARBITER])

    assert refused == ScenarioRefused("Scenario S1 has no question waiting.")
    assert held(run).scenario.status == "failing"
    assert len(tasks_of(run, ARBITER)) == arbiters


async def test_an_answer_for_a_retired_or_unknown_scenario_is_refused_queueing_nothing() -> None:
    run = ScenarioSetRun(FakeStore())
    await asked(run)
    arbiters = len(tasks_of(run, ARBITER))
    await run.scenarios.change(1, retire_scenario)

    assert await run.judging.answer(1, ANSWER, ROLES[ARBITER]) == ScenarioRefused(
        "Scenario S1 is retired."
    )
    assert await run.judging.answer(9, ANSWER, ROLES[ARBITER]) == ScenarioRefused("No scenario S9.")
    assert len(tasks_of(run, ARBITER)) == arbiters


class GatedStore(FakeStore):
    """A store whose updates of a scenario wait for :attr:`gate` while it's set, counting those
    waiting in :attr:`waiting`."""

    def __init__(self) -> None:
        super().__init__()
        self.gate: asyncio.Event | None = None
        self.waiting = 0

    async def update_scenario(self, stored: StoredScenario) -> bool:
        if self.gate is not None:
            self.waiting += 1
            await self.gate.wait()
        return await super().update_scenario(stored)


async def test_an_answer_to_a_scenario_retired_meanwhile_is_refused_queueing_nothing() -> None:
    store = GatedStore()
    run = ScenarioSetRun(store)
    await asked(run)
    arbiters = len(tasks_of(run, ARBITER))
    store.gate = asyncio.Event()
    retiring = asyncio.create_task(run.scenarios.change(1, retire_scenario))
    await eventually(lambda: store.waiting == 1, poll=0)

    answering = asyncio.create_task(run.judging.answer(1, ANSWER, ROLES[ARBITER]))
    await asyncio.sleep(0)
    store.gate.set()

    assert isinstance(await retiring, StoredScenario)
    assert await answering == ScenarioRefused("Scenario S1 is retired.")
    assert len(tasks_of(run, ARBITER)) == arbiters


async def add_asked(host: WorkspaceHost) -> None:
    added = await host.scenarios.add(OPEN_SCENARIO)
    assert isinstance(added, StoredScenario)

    def ask(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
        return ask_owner(stored, QUESTION)

    await host.scenarios.change(added.id, ask)


async def answer(host: WorkspaceHost, command: AnswerScenario) -> list[Event]:
    connection = await joined(host, "owner", read=True)
    await say(connection, "answer", command)
    return await received(connection)


def arbiters_of(host: WorkspaceHost) -> list[TaskState]:
    return [state for state in host._board.tasks if state.task.role == ARBITER]


def held_in(host: WorkspaceHost) -> StoredScenario:
    found = host.scenarios.find(1)
    assert found is not None
    return found


def questions(host: WorkspaceHost) -> list[str | None]:
    return [shown.question for shown in host.scenarios.snapshot]


async def test_answering_a_question_is_accepted_publishing_the_scenario_and_an_arbiter() -> None:
    host = host_over(FakeStore())
    await add_asked(host)
    events = await answer(host, AnswerScenario(scenario_id=1, answer=ANSWER))
    await host.close()

    assert outcome(events) == CommandAccepted(command_id="answer", disposition="handled")
    changed = [event for event in events if isinstance(event, ScenarioChanged)]
    assert [(e.status, e.question) for e in changed][:1] == [("failing", None)]
    assert {(e.status, e.question) for e in changed} == {("failing", None)}
    [arbiter] = arbiters_of(host)
    assert f'"{QUESTION}": {ANSWER}' in arbiter.task.prompt


async def test_answering_a_scenario_with_no_question_is_refused_as_invalid() -> None:
    host = host_over(FakeStore())
    await host.scenarios.add(OPEN_SCENARIO)
    events = await answer(host, AnswerScenario(scenario_id=1, answer=ANSWER))
    await host.close()

    assert outcome(events) == CommandRefused(
        command_id="answer", code=INVALID, message="Scenario S1 has no question waiting."
    )
    assert arbiters_of(host) == []


async def test_answering_with_the_arbiter_disabled_is_refused_keeping_the_question() -> None:
    disabled = {**ROLES, ARBITER: ROLES[ARBITER].model_copy(update={"enabled": False})}
    host = host_for(store=FakeStore(), clock=Ticks(), new_id=lambda: OPEN, roles=disabled)
    await add_asked(host)
    events = await answer(host, AnswerScenario(scenario_id=1, answer=ANSWER))
    await host.close()

    assert outcome(events) == CommandRefused(
        command_id="answer", code=NOT_CONFIGURED, message=disabled_note(ARBITER)
    )
    assert (held_in(host).scenario.status, held_in(host).scenario.question) == (
        "disputed",
        QUESTION,
    )
    assert arbiters_of(host) == []


class FailingOnce(FakeStore):
    """A store whose next update of a scenario fails while :attr:`failing` is set, clearing it,
    and every other works."""

    def __init__(self) -> None:
        super().__init__()
        self.failing = False

    async def update_scenario(self, stored: StoredScenario) -> bool:
        if self.failing:
            self.failing = False
            raise StorageFailed("disk full", "orbit.db", "disk full", StorageErrorKind.UNKNOWN)
        return await super().update_scenario(stored)


async def test_a_failed_save_refuses_the_answer_and_a_retry_queues_one_arbiter() -> None:
    store = FailingOnce()
    host = host_over(store)
    await add_asked(host)
    store.failing = True
    failed = await answer(host, AnswerScenario(scenario_id=1, answer=ANSWER))
    kept = (held_in(host).scenario.status, held_in(host).scenario.question, arbiters_of(host))
    retried = await answer(host, AnswerScenario(scenario_id=1, answer=ANSWER))
    await host.close()

    refused = outcome(failed)
    assert isinstance(refused, CommandRefused)
    assert (refused.code, "disk full" in refused.message) == (INTERNAL, True)
    assert kept == ("disputed", QUESTION, [])
    assert outcome(retried) == CommandAccepted(command_id="answer", disposition="handled")
    assert (held_in(host).scenario.status, held_in(host).scenario.question) == ("failing", None)
    assert len(arbiters_of(host)) == 1


async def test_a_read_only_views_answer_is_refused_as_not_active() -> None:
    host = host_over(stored())
    await add_asked(host)
    viewer = await viewing(host, "viewer")
    await say(viewer, "answer", AnswerScenario(scenario_id=1, answer=ANSWER))
    refused = outcome(await received(viewer))
    await host.close()

    assert isinstance(refused, CommandRefused)
    assert refused.code == NOT_ACTIVE
    assert questions(host) == [QUESTION]
    assert arbiters_of(host) == []


@pytest.mark.parametrize("given", ["", "x" * (MAX_SCENARIO_ANSWER_CHARACTERS + 1)])
def test_an_empty_or_too_long_answer_is_refused_by_the_model(given: str) -> None:
    with pytest.raises(ValidationError):
        AnswerScenario(scenario_id=1, answer=given)
