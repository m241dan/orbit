import asyncio
from typing import Any

from orbit.agent.application.ports import Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.background_tests import BackgroundTest
from orbit.agent.domain.merge_pass import NOT_BLOCKING
from orbit.agent.domain.reviews import ReviewLimits
from orbit.agent.domain.triggers import SetOutcome, Trigger
from orbit.agent.domain.verification import CheckSet, StepFailed, VerificationStep
from orbit.protocol import (
    CODER,
    REVIEWER,
    TESTS_REVIEWER,
    Event,
    TaskListChanged,
    TaskState,
    TaskStatus,
    TurnEndReason,
)
from tests.agent_fakes import (
    LINT,
    ROLES,
    TRIGGERS,
    Call,
    FakeBackgroundFindings,
    FakeTree,
    Script,
    Steps,
    agent_exited,
    board,
    board_of,
    checking,
    claims_done,
    files,
    holds_of,
    read_notices,
    reports,
    session_for,
    settle,
    start,
)
from tests.lens_sessions import files as merge_files
from tests.waiting import eventually

MUTATION = VerificationStep("Mutation tests", ("mutmut", "run"), "mutation")
MUTATION_SET = CheckSet("mutation", (MUTATION,))

RUN_MUTATION = Trigger.model_validate(
    {"on": "task_landed", "checks": "mutation", "when": {"role": CODER, "origin": "manual"}}
)

MUTATION_REPORT = Trigger(
    on="set_finished",
    role=TESTS_REVIEWER,
    prompt="Look into {set}, {status} at {commit}.\n\n{output}",
    when={"set": "mutation", "status": "failed"},
)

FUZZ_SET = CheckSet("fuzz", (MUTATION,), background="on")

FUZZ_REPORT = MUTATION_REPORT.model_copy(update={"when": {"set": "fuzz", "status": "failed"}})

BLOCKING_TESTS_ROLES = {
    **ROLES,
    TESTS_REVIEWER: ROLES[TESTS_REVIEWER].model_copy(update={"blocking_findings": True}),
}

SET_MERGE = Trigger(
    on="reviews_finished",
    role=REVIEWER,
    prompt="{title}\n\n{findings}\n\nAt most {cap}.",
    when={"findings": "some", "review": "set"},
)

OFF = ("review", "merge-pass")


def mutation_triggers(**more: Trigger) -> dict[str, Trigger]:
    off = {name: TRIGGERS[name].model_copy(update={"enabled": False}) for name in OFF}
    return {**TRIGGERS, **off, "run-mutation": RUN_MUTATION} | more


def with_mutation(steps: Steps) -> dict[str, Any]:
    return {"verification": checking((LINT,), steps), "sets": (MUTATION_SET,)}


def reporting(
    steps: Steps, *scripts: Script, reviewers: tuple[Script, ...] = (), **options: Any
) -> WorkspaceHost:
    defaults: dict[str, Any] = {
        "triggers": mutation_triggers(),
        "review": True,
        **with_mutation(steps),
    }
    session, _, _ = session_for(
        *scripts, reviewers=reviewers, tree=FakeTree(), **(defaults | options)
    )
    return session


async def run_until(session: WorkspaceHost, *statuses: TaskStatus) -> list[Event]:
    """The events of ``session`` once the user's task ran, mutation's run ended and the board's
    tasks stand at ``statuses``; the session is closed after."""
    exited = agent_exited("set-mutation")

    def done(events: list[Event]) -> bool:
        ran = any(exited(event) for event in events)
        return ran and _standing(events, statuses)

    await start(session)
    events = await asyncio.wait_for(settle(session, until=done), 10)
    await session.close()
    return events


def _standing(events: list[Event], statuses: tuple[TaskStatus, ...]) -> bool:
    if not any(isinstance(event, TaskListChanged) for event in events):
        return False
    return tuple(t.status for t in board(events)) == statuses


def shown(tasks: tuple[TaskState, ...]) -> list[tuple[str, str, str | None, int, TaskStatus]]:
    return [(t.task.role, t.origin, t.batch, t.round, t.status) for t in tasks]


async def test_a_failing_mutation_run_goes_to_the_tests_lens_and_one_merge_pass() -> None:
    session = reporting(
        Steps(True, False, True),
        claims_done,
        reports(("Mutants survive in the parser", "normal")),
        claims_done,
        reviewers=(files("Kill the parser's mutants", ["F1"], []),),
        triggers=mutation_triggers(**{"mutation-report": MUTATION_REPORT, "merge": SET_MERGE}),
    )
    events = await run_until(session, "completed", "completed", "completed", "completed")

    tasks = board(events)
    assert shown(tasks) == [
        (CODER, "manual", None, 0, "completed"),
        (TESTS_REVIEWER, "mutation-report", None, 0, "completed"),
        (REVIEWER, "merge", None, 0, "completed"),
        (CODER, "merge", "batch-1", 1, "completed"),
    ]
    assert tasks[1].task.prompt == (
        "Look into mutation, failed at base.\n\nMutation tests failed. Its output:\n\n1 test failed"
    )
    assert tasks[1].queued_as == "review"
    assert tasks[2].task.prompt == (
        "Merge the findings of the mutation report at base\n\n"
        f"F1 · {TESTS_REVIEWER} · normal: Mutants survive in the parser\nWhy.\n\nAt most 5."
    )
    assert read_notices(events) == []


async def test_a_set_report_of_a_provable_lens_queues_no_prover_and_keeps_no_proof_states() -> None:
    session = reporting(
        Steps(True, False, True),
        claims_done,
        reports(("Mutants survive in the parser", "normal")),
        claims_done,
        reviewers=(files("Kill the parser's mutants", ["F1"], []),),
        triggers=mutation_triggers(**{"mutation-report": MUTATION_REPORT, "merge": SET_MERGE}),
    )
    events = await run_until(session, "completed", "completed", "completed", "completed")

    tasks = board(events)
    assert ROLES[TESTS_REVIEWER].provable
    assert [t.task.role for t in tasks] == [CODER, TESTS_REVIEWER, REVIEWER, CODER]
    assert [finding.proof for finding in tasks[1].findings] == [None]


async def test_a_failing_reporting_set_no_trigger_listens_for_gives_its_notice() -> None:
    passed_only = MUTATION_REPORT.model_copy(update={"when": {"status": "passed"}})
    session = reporting(
        Steps(True, False),
        claims_done,
        triggers=mutation_triggers(**{"mutation-report": passed_only}),
    )
    events = await run_until(session, "completed")

    assert read_notices(events) == [
        "mutation reported: Mutation tests failed. Its output ended:\n\n1 test failed"
    ]


async def test_a_trigger_naming_a_set_there_is_none_of_never_listens() -> None:
    renamed = MUTATION_REPORT.model_copy(update={"when": {"set": "mutants"}})
    session = reporting(
        Steps(True, False), claims_done, triggers=mutation_triggers(**{"report": renamed})
    )
    events = await run_until(session, "completed")

    assert [t.task.role for t in board(events)] == [CODER]
    assert len(read_notices(events)) == 1


MUTATION_NOTICE = "mutation reported: Mutation tests failed. Its output ended:\n\n1 test failed"


def gated(gate: asyncio.Event) -> Script:
    """A task that claims done once ``gate`` opens."""

    async def look(call: Call) -> TurnEndReason:
        await call("get_task")
        await gate.wait()
        await call("complete_task", summary="Looked")
        return "completed"

    return look


async def test_a_listening_trigger_held_back_by_not_queued_leaves_the_notice() -> None:
    gate = asyncio.Event()
    look = Trigger(on="task_landed", role=TESTS_REVIEWER, prompt="Look.", when={"origin": "manual"})
    held = MUTATION_REPORT.model_copy(update={"guards": ("not-queued",)})
    session = reporting(
        Steps(True, False),
        claims_done,
        gated(gate),
        triggers=mutation_triggers(look=look, **{"mutation-report": held}),
    )
    await start(session)
    events: list[Event] = []
    collecting = asyncio.ensure_future(settle(session, events))
    await eventually(lambda: read_notices(events))
    gate.set()
    await asyncio.wait_for(collecting, 10)
    await session.close()

    assert shown(board(events)) == [
        (CODER, "manual", None, 0, "completed"),
        (TESTS_REVIEWER, "look", None, 0, "completed"),
    ]
    assert read_notices(events) == [MUTATION_NOTICE]


SMOKE = VerificationStep("Smoke tests", ("smoke",), "smoke")


async def test_a_listening_trigger_that_only_runs_another_set_leaves_the_notice() -> None:
    run_smoke = Trigger.model_validate(
        {"on": "set_finished", "checks": "smoke", "when": {"set": "mutation", "status": "failed"}}
    )
    steps = Steps(True, False, True)
    session = reporting(
        steps,
        claims_done,
        triggers=mutation_triggers(**{"run-smoke": run_smoke}),
        verification=checking((LINT,), steps),
        sets=(MUTATION_SET, CheckSet("smoke", (SMOKE,))),
    )
    exited = agent_exited("set-smoke")
    await start(session)
    events = await asyncio.wait_for(
        settle(session, until=lambda events: any(exited(event) for event in events)), 10
    )
    await session.close()

    assert steps.runs == ["Lint", "Mutation tests", "Smoke tests"]
    assert [t.task.role for t in board(events)] == [CODER]
    assert read_notices(events) == [MUTATION_NOTICE]


async def test_a_review_rounds_trigger_queues_its_task_with_no_notice_while_reviews_run() -> None:
    rounds = MUTATION_REPORT.model_copy(update={"guards": ("review-rounds",)})
    session = reporting(
        Steps(True, False),
        claims_done,
        claims_done,
        triggers=mutation_triggers(**{"mutation-report": rounds}),
    )
    events = await run_until(session, "completed", "completed")

    assert [t.task.role for t in board(events)] == [CODER, TESTS_REVIEWER]
    assert read_notices(events) == []


async def test_without_reviews_a_listening_trigger_queues_its_task_with_no_notice() -> None:
    session = reporting(
        Steps(True, False),
        claims_done,
        claims_done,
        triggers=mutation_triggers(**{"mutation-report": MUTATION_REPORT}),
        review=False,
    )
    events = await run_until(session, "completed", "completed")

    assert shown(board(events))[1] == (TESTS_REVIEWER, "mutation-report", None, 0, "completed")
    assert read_notices(events) == []


async def test_a_hidden_sets_report_names_its_failed_step_without_its_output() -> None:
    hidden = CheckSet("mutation", (MUTATION,), visibility="hidden")
    session = reporting(
        Steps(True, StepFailed("SECRET-MARKER")),
        claims_done,
        claims_done,
        triggers=mutation_triggers(**{"mutation-report": MUTATION_REPORT}),
        review=False,
        sets=(hidden,),
    )
    events = await run_until(session, "completed", "completed")

    report = board(events)[1]
    assert report.task.prompt == (
        "Look into mutation, failed at base.\n\nMutation tests failed. Its output is hidden."
    )
    assert [event for event in events if "SECRET-MARKER" in repr(event)] == []


PASSED = Trigger(
    on="set_finished",
    role=CODER,
    prompt="{set} {status} at {commit}.\n\n{output}\n\nFrom {trigger}.",
    when={"status": "passed"},
)


async def test_a_passing_run_raises_passed_with_no_output_queuing_an_ordinary_task() -> None:
    session = reporting(Steps(True, True), claims_done, triggers=mutation_triggers(passed=PASSED))
    events = await run_until(session, "completed", "pending")

    tasks = board(events)
    assert shown(tasks) == [
        (CODER, "manual", None, 0, "completed"),
        (CODER, "passed", None, 0, "pending"),
    ]
    assert tasks[1].task.prompt == "mutation passed at base.\n\nFrom passed."
    assert tasks[1].queued_as == "task"
    assert read_notices(events) == []


async def test_without_reviews_a_trigger_on_a_sets_end_still_queues_its_task() -> None:
    session = reporting(
        Steps(True, True), claims_done, triggers=mutation_triggers(passed=PASSED), review=False
    )
    events = await run_until(session, "completed", "pending")

    assert shown(board(events))[1] == (CODER, "passed", None, 0, "pending")


async def test_a_background_sets_report_queues_its_trigger_with_the_report_as_its_output() -> None:
    session = reporting(
        Steps(True),
        triggers=mutation_triggers(**{"mutation-report": MUTATION_REPORT}),
    )
    await start(session)
    outcome = SetOutcome("mutation", "base", report="mutation found 1 new problem.")
    queued = await session.findings_reporter.finish_set(outcome)
    tasks = board_of(session).tasks
    await session.close()

    assert queued is True
    [task] = [each for each in tasks if each.origin == "mutation-report"]
    assert (
        task.task.prompt == "Look into mutation, failed at base.\n\nmutation found 1 new problem."
    )


async def test_a_background_sets_report_no_trigger_hears_queues_nothing() -> None:
    session = reporting(Steps(True))
    await start(session)
    outcome = SetOutcome("mutation", "base", report="mutation found 1 new problem.")
    queued = await session.findings_reporter.finish_set(outcome)
    await session.close()

    assert queued is False


def test_a_hosts_findings_reporter_keeps_its_keys_in_the_given_store_up_to_lens_findings() -> None:
    store = FakeBackgroundFindings()
    session, _, _ = session_for(
        background_findings=store, review_limits=ReviewLimits(lens_findings=3)
    )

    reporter = session.findings_reporter

    assert reporter.store is store
    assert reporter.find_lens_findings() == 3


def test_a_hosts_findings_reporter_keeps_held_unmarked_keys_between_reads() -> None:
    session, _, _ = session_for()
    test = BackgroundTest("a", "fuzz")

    session.findings_reporter.unmarked.hold(test, {"a"})

    assert session.findings_reporter.unmarked.find(test) == {"a"}


async def test_an_ordinary_sets_blocking_finding_from_a_blocking_lens_stays_blocking() -> None:
    session = reporting(
        Steps(True, False, True),
        claims_done,
        reports(("Mutants survive in the parser", "blocking")),
        claims_done,
        reviewers=(files("Kill the parser's mutants", ["F1"], []),),
        triggers=mutation_triggers(**{"mutation-report": MUTATION_REPORT, "merge": SET_MERGE}),
        roles=BLOCKING_TESTS_ROLES,
    )
    events = await run_until(session, "completed", "completed", "completed", "completed")

    tasks = board(events)
    assert [finding.blocking for finding in tasks[1].findings] == [True]
    assert f"F1 · {TESTS_REVIEWER} · blocking: Mutants survive" in tasks[2].task.prompt


async def background_report(lens: list[Reply], merge: list[Reply]) -> WorkspaceHost:
    session = reporting(
        Steps(True),
        claims_done,
        reports(("The fuzzer crashes the parser", "blocking"), replies=lens),
        reviewers=(merge_files(("Fix the crash", "F1", "blocking"), replies=merge),),
        triggers=mutation_triggers(**{"fuzz-report": FUZZ_REPORT, "merge": SET_MERGE}),
        sets=(FUZZ_SET,),
        roles=BLOCKING_TESTS_ROLES,
    )
    await start(session)
    await eventually(lambda: [t.status for t in board_of(session).tasks] == ["completed"])
    outcome = SetOutcome("fuzz", "base", report="fuzz found 1 new problem.")
    await session.findings_reporter.finish_set(outcome)
    await eventually(lambda: {t.status for t in board_of(session).tasks} == {"completed"})
    return session


async def test_a_background_sets_blocking_finding_is_taken_as_normal_and_holds_nothing() -> None:
    lens: list[Reply] = []
    merge: list[Reply] = []
    session = await background_report(lens, merge)
    tasks = board_of(session).tasks
    holds = holds_of(session)
    await session.close()

    assert [t.origin for t in tasks] == ["manual", "fuzz-report", "merge"]
    assert lens == [Reply("Recorded as F1.")]
    assert [finding.blocking for finding in tasks[1].findings] == [False]
    assert merge == [Reply(NOT_BLOCKING, is_error=True)]
    assert holds is not None and not holds.held
