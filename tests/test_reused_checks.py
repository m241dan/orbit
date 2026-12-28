import asyncio
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.ports import ChangedPaths, ContainerScan, Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Claim, Verification, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import (
    EMPTY_WINDOW,
    CheckCall,
    CheckRun,
    CheckTicket,
    CheckWindow,
    Reuse,
    ReuseStop,
    decide_reuse,
    record_call_start,
    record_check_run,
)
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.domain.verification import VerificationStep
from orbit.execution import ignore_awaited
from orbit.protocol import (
    Event,
    Notice,
    TaskSpec,
    ToolCallFinished,
    ToolCallStarted,
    TurnEndReason,
    VerificationFinished,
    VerificationResult,
    VerificationStarted,
)
from orbit.tracing import AttributeKey, AttributeValue, SpanEventName, use_span
from tests.agent_fakes import (
    RUN_PLACE,
    STEP,
    FakeHost,
    FakeTree,
    Steps,
    build_desk,
    local_step_images,
)
from tests.claim_fakes import (
    BUILD,
    EDIT,
    RUNTIME,
    Call,
    FakeLiveProcesses,
    FedLauncher,
    Feed,
    Watch,
    completion,
    started,
)
from tests.habitat_fakes import EventSpan


def scan_with(live: FakeLiveProcesses, container_id: str) -> ContainerScan:
    return partial(live, container_id)


LINT = VerificationStep(name="Lint", command=("ruff", "check"))
TYPES = VerificationStep(name="Types", command=("mypy",))
CHECKS = (STEP, LINT, TYPES)

WEB = VerificationStep(name="Web", command=("npm", "test"), paths=("web/**",))

PICKING = (WEB, *CHECKS)

BASH = ToolCallStarted(
    turn_id="agent-1", agent_id="agent-1", call_id="bash", name="Bash", arguments={}
)

PASSED = "All verification steps passed."


class EditedTree:
    def __init__(self) -> None:
        self.state = "edited"

    async def __call__(self, root: str) -> str:
        return self.state


def find_steps(span: EventSpan) -> list[tuple[AttributeValue, AttributeValue, AttributeValue]]:
    return [
        (
            event[AttributeKey.STEP_NAME],
            event[AttributeKey.STEP_RESULT],
            event[AttributeKey.STEP_DURATION_MS],
        )
        for name, event in span.events
        if name == SpanEventName.VERIFY_STEP
    ]


Script = Callable[[Call, Feed, EditedTree], Coroutine[Any, Any, None]]
"""Plays the agent up to its ``complete_task``, editing the workspace it's given."""


@dataclass
class Verified:
    runs: list[str]
    events: list[Event]
    span: EventSpan
    replies: list[Reply]

    def verified(self, ran: int) -> list[str]:
        return self.runs[ran:]

    def finished(self) -> list[tuple[int, VerificationResult]]:
        return [(e.step, e.result) for e in self.events if isinstance(e, VerificationFinished)]

    def started(self) -> list[int]:
        return [e.step for e in self.events if isinstance(e, VerificationStarted)]

    def notes(self) -> list[str]:
        return [e.message for e in self.events if isinstance(e, Notice)]


async def run_check(call: Call, feed: Feed, step: VerificationStep, number: int) -> None:
    feed(started(f"check-{number}", "run_check", step=step.name))
    await call("run_check", step=step.name)


async def runs_checks(
    call: Call, feed: Feed, steps: Sequence[VerificationStep], number: int = 0
) -> None:
    for offset, step in enumerate(steps):
        await run_check(call, feed, step, number + offset)


async def change_src(root: str, before: str, after: str) -> list[str]:
    return ["src/orbit/cli.py"]


async def verify(
    script: Script,
    *results: bool,
    live: FakeLiveProcesses | None = None,
    checks: tuple[VerificationStep, ...] = CHECKS,
    changed: ChangedPaths | None = None,
) -> Verified:
    workspace = EditedTree()
    replies: list[Reply] = []
    events: list[Event] = []

    async def plays(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
        await call("get_task")
        await script(call, feed, workspace)
        feed(completion())
        replies.append(await call("complete_task", summary="done"))
        return "completed"

    async def publish(event: Event) -> None:
        events.append(event)

    watch = Watch()
    host = FakeHost()
    desk, _ = build_desk(
        publish,
        host=host,
        task_checks=checks,
        launchers={CLAUDE: FedLauncher(host, plays, watch)},
        container_scanner=partial(scan_with, live or FakeLiveProcesses()),
    )
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, publish)
    steps = Steps(*results)
    verification = Verification(steps, workspace, changed_paths=changed)
    verifier = Verifier(verification, lambda: checks, tasks, publish, FakeTree())
    verifier.images = local_step_images()
    run = watch.run = AgentRun(task_id, tasks, verifier, desk)
    with use_span(EventSpan("task")) as span:
        await asyncio.wait_for(run.run("base", ".", place=RUN_PLACE), 10)
    return Verified(steps.runs, events, span, replies)


async def runs_every_check(call: Call, feed: Feed, workspace: EditedTree) -> None:
    await runs_checks(call, feed, CHECKS)


async def test_steps_the_agent_ran_last_in_order_are_reused_not_run_again() -> None:
    verified = await verify(runs_every_check, True, True, True)

    assert verified.verified(3) == []
    assert verified.started() == []
    assert verified.finished() == [(0, "reused"), (1, "reused"), (2, "reused")]
    assert find_steps(verified.span) == [
        (STEP.name, "reused", 0),
        (LINT.name, "reused", 0),
        (TYPES.name, "reused", 0),
    ]
    assert [reply.text.startswith(PASSED) for reply in verified.replies] == [True]


async def test_a_reused_step_is_shown_reused() -> None:
    verified = await verify(runs_every_check, True, True, True)

    statuses = [
        [step.status for step in event.steps]
        for event in verified.events
        if event.type == "verification_changed"
    ]
    assert ["reused", "reused", "reused"] in statuses


async def test_picked_steps_the_agent_ran_are_reused_past_one_the_change_drops() -> None:
    verified = await verify(runs_every_check, True, True, True, checks=PICKING, changed=change_src)

    assert verified.verified(3) == []
    assert verified.finished() == [(0, "reused"), (1, "reused"), (2, "reused")]
    assert find_steps(verified.span) == [
        (STEP.name, "reused", 0),
        (LINT.name, "reused", 0),
        (TYPES.name, "reused", 0),
    ]
    assert [reply.text.startswith(PASSED) for reply in verified.replies] == [True]


async def runs_all_but_the_first(call: Call, feed: Feed, workspace: EditedTree) -> None:
    await runs_checks(call, feed, CHECKS[1:])


async def test_steps_run_without_the_first_are_all_run_again() -> None:
    verified = await verify(runs_all_but_the_first, True, True, True, True, True)

    assert verified.verified(2) == [STEP.name, LINT.name, TYPES.name]
    assert verified.finished() == [(0, "passed"), (1, "passed"), (2, "passed")]


async def runs_bash_after_the_checks(call: Call, feed: Feed, workspace: EditedTree) -> None:
    await runs_checks(call, feed, CHECKS)
    feed(BASH)


async def test_a_foreign_call_after_the_checks_has_every_step_run() -> None:
    verified = await verify(runs_bash_after_the_checks, *[True] * 6)

    assert verified.verified(3) == [STEP.name, LINT.name, TYPES.name]


async def edits_after_the_checks(call: Call, feed: Feed, workspace: EditedTree) -> None:
    await runs_checks(call, feed, CHECKS)
    workspace.state = "edited again"


async def test_a_change_after_the_checks_has_every_step_run() -> None:
    verified = await verify(edits_after_the_checks, *[True] * 6)

    assert verified.verified(3) == [STEP.name, LINT.name, TYPES.name]


async def runs_the_first_two(call: Call, feed: Feed, workspace: EditedTree) -> None:
    await runs_checks(call, feed, CHECKS[:2])


async def test_the_leading_steps_run_are_reused_and_the_rest_run() -> None:
    verified = await verify(runs_the_first_two, True, True, True)

    assert verified.verified(2) == [TYPES.name]
    assert verified.started() == [2]
    assert verified.finished() == [(0, "reused"), (1, "reused"), (2, "passed")]
    assert [(name, result) for name, result, _ in find_steps(verified.span)] == [
        (STEP.name, "reused"),
        (LINT.name, "reused"),
        (TYPES.name, "passed"),
    ]
    assert [reply.text.startswith(PASSED) for reply in verified.replies] == [True]


async def test_a_step_failing_after_those_reused_is_reported_as_the_failure() -> None:
    verified = await verify(runs_the_first_two, True, True, False)

    assert verified.verified(2) == [TYPES.name]
    assert verified.finished() == [(0, "reused"), (1, "reused"), (2, "failed")]
    [reply] = verified.replies
    assert TYPES.name in reply.text
    assert not reply.text.startswith(PASSED)


async def test_a_stray_process_at_the_claim_has_every_step_run() -> None:
    live = FakeLiveProcesses(RUNTIME, RUNTIME | {BUILD})

    verified = await verify(runs_every_check, *[True] * 6, live=live)

    assert verified.verified(3) == [STEP.name, LINT.name, TYPES.name]


async def test_a_check_without_reuse_runs_every_step() -> None:
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    steps = Steps(True, True, True)
    verification = Verification(steps, EditedTree())
    verifier = Verifier(verification, lambda: CHECKS, Tasks(board, ignore_awaited), ignore_awaited)
    verifier.images = local_step_images()

    failure = await verifier.check(task_id, "base", ".")

    assert failure is None
    assert steps.runs == [STEP.name, LINT.name, TYPES.name]


async def runs_a_pass(call: Call, feed: Feed, workspace: EditedTree) -> None:
    feed(started("pass", "run_check"))
    await call("run_check")


async def test_steps_a_pass_ran_are_reused_as_separate_checks_would_be() -> None:
    verified = await verify(runs_a_pass, True, True, True)

    assert verified.verified(3) == []
    assert verified.finished() == [(0, "reused"), (1, "reused"), (2, "reused")]
    assert [reply.text.startswith(PASSED) for reply in verified.replies] == [True]


EDIT_FINISHED = ToolCallFinished(turn_id="agent-1", agent_id="agent-1", call_id="edit", output="")


async def fixes_a_failed_check_then_runs_a_pass(
    call: Call, feed: Feed, workspace: EditedTree
) -> None:
    await run_check(call, feed, STEP, 0)
    feed(EDIT)
    workspace.state = "fixed"
    feed(EDIT_FINISHED)
    await runs_a_pass(call, feed, workspace)


async def test_a_pass_after_a_failed_check_and_its_fix_has_every_step_reused() -> None:
    verified = await verify(fixes_a_failed_check_then_runs_a_pass, False, True, True, True)

    assert verified.verified(4) == []
    assert verified.finished() == [(0, "reused"), (1, "reused"), (2, "reused")]


async def test_a_pass_that_failed_at_a_step_reuses_the_steps_before_it() -> None:
    verified = await verify(runs_a_pass, True, False, True, True)

    assert verified.verified(2) == [LINT.name, TYPES.name]
    assert verified.finished() == [(0, "reused"), (1, "passed"), (2, "passed")]


NARROWING = VerificationStep(name="Narrowing", command=("pytest",), narrows=True)
WITH_NARROWING = (STEP, NARROWING, TYPES)


async def runs_each_check_with_narrowing(call: Call, feed: Feed, workspace: EditedTree) -> None:
    await runs_checks(call, feed, WITH_NARROWING)


async def runs_each_check_then_a_pass(call: Call, feed: Feed, workspace: EditedTree) -> None:
    await runs_checks(call, feed, WITH_NARROWING)
    await runs_a_pass(call, feed, workspace)


async def test_a_narrowed_check_has_its_step_and_every_later_one_run_again() -> None:
    verified = await verify(runs_each_check_with_narrowing, *[True] * 5, checks=WITH_NARROWING)

    assert verified.verified(3) == [NARROWING.name, TYPES.name]
    assert verified.finished() == [(0, "reused"), (1, "passed"), (2, "passed")]
    assert verified.notes() == ["Reused 1 of 3 checks: Narrowing ran only what the changes affect"]
    assert find_reuse_attributes(verified.span) == {
        "orbit.verify.reuse": "narrowed",
        "orbit.verify.reuse_detail": NARROWING.name,
        "orbit.verify.reuse_strays": 0,
    }


async def test_a_pass_after_a_narrowed_check_has_every_step_reused() -> None:
    verified = await verify(runs_each_check_then_a_pass, *[True] * 6, checks=WITH_NARROWING)

    assert verified.verified(6) == []
    assert verified.finished() == [(0, "reused"), (1, "reused"), (2, "reused")]


def find_reuse_attributes(span: EventSpan) -> dict[str, AttributeValue]:
    return {key: value for key, value in span.attributes.items() if "reuse" in key}


async def test_a_claim_reusing_every_step_notes_the_count_before_the_steps() -> None:
    verified = await verify(runs_every_check, True, True, True)

    assert find_reuse_attributes(verified.span) == {
        "orbit.verify.reuse": 3,
        "orbit.verify.reuse_detail": "",
        "orbit.verify.reuse_strays": 0,
    }
    first = verified.events.index(Notice(message="Reused 3 of 3 checks."))
    finished = [i for i, e in enumerate(verified.events) if isinstance(e, VerificationFinished)]
    assert first < min(finished)


SECOND_RUN_TREE = "edited again"

RUNTIME_ENVIRONMENT = "digest:local"


def _checked(window: CheckWindow, step: VerificationStep, trees: tuple[str, str]) -> CheckWindow:
    started_window = record_call_start(window, step.name, CheckCall(step.name))
    run = CheckRun(step.name, step.command, "passed", trees[0], trees[1], RUNTIME_ENVIRONMENT)
    return record_check_run(started_window, CheckTicket(step.name, 0), run)


async def check_claimed(
    claim: Claim, checks: tuple[VerificationStep, ...], *results: bool, before: str = "base"
) -> Verified:
    return await check_claims((claim,), checks, *results, before=before)


async def check_claims(
    claims: Sequence[Claim],
    checks: tuple[VerificationStep, ...],
    *results: bool,
    before: str = "base",
) -> Verified:
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    events: list[Event] = []

    async def publish(event: Event) -> None:
        events.append(event)

    steps = Steps(*results)
    verification = Verification(steps, EditedTree())
    verifier = Verifier(verification, lambda: checks, Tasks(board, publish), publish)
    verifier.images = local_step_images()
    with use_span(EventSpan("task")) as span:
        for claim in claims:
            await verifier.check(task_id, before, ".", claim)
    return Verified(steps.runs, events, span, [])


async def test_a_claim_stopped_by_a_changed_tree_notes_the_reason_and_the_step() -> None:
    lint = _checked(EMPTY_WINDOW, LINT, ("edited", "edited"))
    window = _checked(lint, STEP, ("edited", SECOND_RUN_TREE))
    claim = Claim(reuse=Reuse(window, RUNTIME_ENVIRONMENT))

    verified = await check_claimed(claim, (LINT, STEP), True)

    assert verified.runs == [STEP.name]
    assert find_reuse_attributes(verified.span) == {
        "orbit.verify.reuse": "tree_changed",
        "orbit.verify.reuse_detail": STEP.name,
        "orbit.verify.reuse_strays": 0,
    }
    assert verified.notes() == ["Reused 1 of 2 checks: the files changed since Unit tests ran"]


async def test_a_claim_whose_completion_wasnt_seen_notes_the_reason_without_detail() -> None:
    claim = Claim(reuse=ReuseStop("completion_not_seen", ""))

    verified = await check_claimed(claim, CHECKS, True, True, True)

    assert find_reuse_attributes(verified.span) == {
        "orbit.verify.reuse": "completion_not_seen",
        "orbit.verify.reuse_detail": "",
        "orbit.verify.reuse_strays": 0,
    }
    assert verified.notes() == [
        "Reused 0 of 3 checks: the complete_task call wasn't reported within 5 seconds"
    ]


CHANGED_SINCE_STEP = Claim(
    reuse=Reuse(_checked(EMPTY_WINDOW, STEP, ("edited", SECOND_RUN_TREE)), RUNTIME_ENVIRONMENT)
)


async def test_a_claim_reusing_every_step_after_a_stopped_one_records_no_detail() -> None:
    reusable = Claim(
        reuse=Reuse(_checked(EMPTY_WINDOW, STEP, ("edited", "edited")), RUNTIME_ENVIRONMENT)
    )

    verified = await check_claims((CHANGED_SINCE_STEP, reusable), (STEP,), True)

    assert find_reuse_attributes(verified.span) == {
        "orbit.verify.reuse": 1,
        "orbit.verify.reuse_detail": "",
        "orbit.verify.reuse_strays": 0,
    }


async def test_a_claim_whose_completion_wasnt_seen_after_a_stopped_one_records_no_detail() -> None:
    unseen = Claim(reuse=ReuseStop("completion_not_seen", ""))

    verified = await check_claims((CHANGED_SINCE_STEP, unseen), (STEP,), True, True)

    assert find_reuse_attributes(verified.span) == {
        "orbit.verify.reuse": "completion_not_seen",
        "orbit.verify.reuse_detail": "",
        "orbit.verify.reuse_strays": 0,
    }


SECRET_STRAY = ProcessIdentity(
    pid=12, start_ticks=3, command='curl -H "Authorization: Bearer secret-token"'
)


async def test_a_claim_stopped_by_strays_records_their_count_and_not_their_commands() -> None:
    strays = frozenset({BUILD, SECRET_STRAY})
    stop = decide_reuse(RUNTIME, strays, None, Reuse(EMPTY_WINDOW, RUNTIME_ENVIRONMENT))

    verified = await check_claimed(Claim(reuse=stop), (STEP,), True)

    assert not any("secret-token" in str(value) for value in verified.span.attributes.values())
    assert find_reuse_attributes(verified.span) == {
        "orbit.verify.reuse": "strays",
        "orbit.verify.reuse_detail": "",
        "orbit.verify.reuse_strays": 2,
    }
    assert any("Authorization: Bearer secret-token" in note for note in verified.notes())


async def test_a_verification_without_a_claim_notes_no_reuse() -> None:
    verified = await check_claimed(Claim(), CHECKS, True, True, True)

    assert find_reuse_attributes(verified.span) == {}
    assert verified.notes() == []


async def test_a_skipped_claimed_verification_notes_no_reuse() -> None:
    claim = Claim(reuse=ReuseStop("completion_not_seen", ""))

    verified = await check_claimed(claim, CHECKS, before="edited")

    assert verified.span.attributes == {"orbit.verify.result": "skipped"}
    assert verified.notes() == []


async def test_a_claim_whose_appeals_agreed_spec_changes_reuses_no_earlier_pass() -> None:
    window = _checked(EMPTY_WINDOW, STEP, ("edited", "edited"))
    claim = Claim(reuse=Reuse(window, RUNTIME_ENVIRONMENT), agreed={"spec/test_parse.py": None})

    verified = await check_claimed(claim, (STEP,), True)

    assert verified.runs == [STEP.name]
    assert find_reuse_attributes(verified.span)["orbit.verify.reuse"] == "proofs"
    assert verified.notes() == ["Every check runs fresh: this task carries proofs."]
