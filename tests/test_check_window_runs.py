"""The check window's runs: each of an agent's run_check calls whose start the stream reported
records how the step came out and the tree before and after it."""

import asyncio

from orbit.agent.api import Verification, VerificationStep
from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.ports import (
    ContainerPlace,
    Publish,
    Reply,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.domain.agent_task import unknown_step
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import (
    CheckEntry,
    CheckRun,
    CheckTicket,
    CheckWindow,
    count_reusable_steps,
)
from orbit.agent.domain.verification import StepKilled, StepOutcome, StepPassed
from orbit.protocol import AssistantMessage, Event, TaskSpec, ToolCallStarted, TurnEndReason
from tests.agent_fakes import (
    RUN_PLACE,
    STEP,
    Call,
    FakeTree,
    Script,
    Steps,
    build_desk,
    local_step_images,
)
from tests.loop_quiet import quiet_within

LOCAL_ENVIRONMENT = "digest:local"
"""The environment check reuse records for a step run from the slice ``local``."""


CHECK_STARTED = ToolCallStarted(
    turn_id="agent-1",
    agent_id="agent-1",
    call_id="check",
    name="mcp__orbit__run_check",
    arguments={"step": STEP.name},
)
"""The agent's ``run_check`` of :data:`STEP`, started."""

KILLED = StepKilled("Killed")


class WorkTree(FakeTree):
    """A coder tree whose state is its tracked ``content`` and the files created in it that git
    doesn't ignore, which steps may change."""

    def __init__(self) -> None:
        super().__init__()
        self.content = "original"
        self.created: set[str] = set()

    async def untracked(self) -> frozenset[str]:
        return frozenset(self.created)

    async def fingerprint(self, root: str) -> object:
        """The tree's state: its content and the created files git doesn't ignore."""
        ignored = set().union(*self.ignored)
        return (self.content, frozenset(self.created - ignored))


async def ignore(event: Event) -> None:
    return None


async def checks_then_claims(call: Call) -> TurnEndReason:
    """Fetches the task, runs :data:`STEP`, and claims the task done."""
    await call("get_task")
    await call("run_check", step=STEP.name)
    await call("complete_task", summary="done")
    return "completed"


async def window_after(
    verification: Verification, tree: FakeTree | None = None, *stream: Event
) -> CheckWindow:
    """The check window of a coder's run, finished, verified by ``verification`` in ``tree``,
    whose agent runs :data:`STEP` once after its stream reports ``stream``."""
    desk, launcher = build_desk(ignore, checks_then_claims, task_checks=(STEP,))
    launcher.streams = [stream]
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore)
    verifier = Verifier(verification, lambda: (STEP,), tasks, ignore, tree)
    verifier.images = local_step_images()
    agent_run = AgentRun(task_id, tasks, verifier, desk)
    await asyncio.wait_for(agent_run.run(None, ".", place=RUN_PLACE), 5)
    return agent_run._run_window.window


def recorded(window: CheckWindow) -> CheckRun:
    """The run of the window's only entry."""
    [entry] = window.entries
    assert entry.run is not None
    return entry.run


async def test_a_passing_step_that_changes_nothing_records_a_pass_on_equal_trees() -> None:
    tree = WorkTree()
    verification = Verification(Steps(True, True), tree.fingerprint)

    run = recorded(await window_after(verification, tree, CHECK_STARTED))

    assert run == CheckRun(
        step=STEP.name,
        command=STEP.command,
        result="passed",
        tree_before=("original", frozenset()),
        tree_after=("original", frozenset()),
        environment=LOCAL_ENVIRONMENT,
    )


async def test_a_step_that_rewrites_a_tracked_file_records_unequal_trees() -> None:
    tree = WorkTree()

    async def formats(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        tree.content = "formatted"
        return StepPassed("reformatted")

    run = recorded(await window_after(Verification(formats, tree.fingerprint), tree, CHECK_STARTED))

    assert (run.result, run.tree_before, run.tree_after) == (
        "passed",
        ("original", frozenset()),
        ("formatted", frozenset()),
    )


async def test_a_step_that_creates_an_untracked_file_records_equal_trees() -> None:
    tree = WorkTree()

    async def creates(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        tree.created.add("coverage.xml")
        return StepPassed("all good")

    run = recorded(await window_after(Verification(creates, tree.fingerprint), tree, CHECK_STARTED))

    assert run.tree_before == run.tree_after == ("original", frozenset())


async def test_a_failing_step_records_a_failed_run() -> None:
    tree = WorkTree()
    verification = Verification(Steps(False, True), tree.fingerprint)

    run = recorded(await window_after(verification, tree, CHECK_STARTED))

    assert run.result == "failed"


async def test_a_step_killed_every_time_records_a_failed_run() -> None:
    tree = WorkTree()
    verification = Verification(Steps(KILLED, KILLED, KILLED, True), tree.fingerprint)

    run = recorded(await window_after(verification, tree, CHECK_STARTED))

    assert run.result == "failed"


async def test_a_killed_step_retried_into_a_pass_records_one_passing_run() -> None:
    tree = WorkTree()
    verification = Verification(Steps(KILLED, True, True), tree.fingerprint)

    run = recorded(await window_after(verification, tree, CHECK_STARTED))

    assert run.result == "passed"


async def test_without_workspace_fingerprinting_the_run_records_no_trees() -> None:
    run = recorded(await window_after(Verification(Steps(True, True)), WorkTree(), CHECK_STARTED))

    assert (run.result, run.tree_before, run.tree_after) == ("passed", None, None)


async def test_a_check_whose_start_the_stream_never_reported_leaves_the_window_without_a_run() -> (
    None
):
    tree = WorkTree()

    window = await window_after(Verification(Steps(True, True), tree.fingerprint), tree)

    assert window.entries == ()


BUILD = VerificationStep(name="build", command=("make",))
TEST = VerificationStep(name="test", command=("pytest",))


def started_check(call_id: str, step: VerificationStep) -> ToolCallStarted:
    """The agent's ``run_check`` ``call_id`` of ``step``, started."""
    return ToolCallStarted(
        turn_id="agent-1",
        agent_id="agent-1",
        call_id=call_id,
        name="mcp__orbit__run_check",
        arguments={"step": step.name},
    )


BUILD_TEST_BUILD = (
    started_check("build-1", BUILD),
    started_check("test", TEST),
    started_check("build-2", BUILD),
)
"""The starts of a ``build``, then a ``test``, then another ``build``."""


class HangsFirstBuild:
    """A step runner whose first ``build`` runs until it's stopped, setting ``began`` once it's
    running, and whose other steps pass."""

    def __init__(self) -> None:
        self.began = asyncio.Event()

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step == BUILD and not self.began.is_set():
            self.began.set()
            await asyncio.Event().wait()
        return StepPassed("all good")


class HoldsFirstTest:
    """A step runner whose first ``test`` runs until ``released``, setting ``began`` once it's
    running, and whose other steps pass."""

    def __init__(self) -> None:
        self.began = asyncio.Event()
        self.released = asyncio.Event()

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step == TEST and not self.began.is_set():
            self.began.set()
            await self.released.wait()
        return StepPassed("all good")


def build_test_run(
    script: Script,
    runner: Steps | HangsFirstBuild | HoldsFirstTest,
    tree: WorkTree,
    stream: tuple[Event, ...] = BUILD_TEST_BUILD,
    publish: Publish = ignore,
) -> AgentRun:
    """A coder's run in ``tree`` whose agent plays ``script`` after its stream reports
    ``stream``, its ``build`` and ``test`` steps run by ``runner``, publishing to ``publish``."""
    desk, launcher = build_desk(publish, script, task_checks=(BUILD, TEST))
    launcher.streams = [stream]
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore)
    verification = Verification(runner, tree.fingerprint)
    verifier = Verifier(verification, lambda: (BUILD, TEST), tasks, ignore, tree)
    verifier.images = local_step_images()
    return AgentRun(task_id, tasks, verifier, desk)


async def reusable(window: CheckWindow, tree: WorkTree) -> int:
    """How many of ``build`` and ``test`` ``window`` lets verification count as passed now."""
    return count_reusable_steps(
        window, (BUILD, TEST), await tree.fingerprint("."), LOCAL_ENVIRONMENT
    )


def builds_before_tests(window: CheckWindow) -> list[CheckEntry]:
    """The ``build`` entries of ``window`` that started before its first ``test`` entry."""
    test = next(entry.position for entry in window.entries if entry.step == TEST.name)
    return [e for e in window.entries if e.step == BUILD.name and e.position < test]


async def runs_tests_then_build(call: Call) -> None:
    """Runs ``test``, then ``build``, and claims the task done."""
    await call("run_check", step=TEST.name)
    await call("run_check", step=BUILD.name)
    await call("complete_task", summary="done")


async def test_a_refused_build_check_takes_no_later_build_run() -> None:
    tree = WorkTree()

    async def refused_first(call: Call) -> TurnEndReason:
        await call("run_check", step=BUILD.name)  # Refused: the task isn't fetched yet.
        await call("get_task")
        await runs_tests_then_build(call)
        return "completed"

    agent_run = build_test_run(refused_first, Steps(True, True, True, True), tree)
    await asyncio.wait_for(agent_run.run(None, ".", place=RUN_PLACE), 5)

    assert builds_before_tests(agent_run._run_window.window) == []
    assert await reusable(agent_run._run_window.window, tree) <= 1


async def test_a_build_check_the_agent_cancels_takes_no_later_build_run() -> None:
    tree = WorkTree()
    runner = HangsFirstBuild()

    async def cancels_first(call: Call) -> TurnEndReason:
        await call("get_task")
        building = asyncio.ensure_future(call("run_check", step=BUILD.name))
        await asyncio.wait_for(runner.began.wait(), 5)
        building.cancel()
        await asyncio.gather(building, return_exceptions=True)
        await runs_tests_then_build(call)
        return "completed"

    agent_run = build_test_run(cancels_first, runner, tree)
    await asyncio.wait_for(agent_run.run(None, ".", place=RUN_PLACE), 5)

    assert builds_before_tests(agent_run._run_window.window) == []
    assert await reusable(agent_run._run_window.window, tree) <= 1


async def test_a_build_check_the_runs_end_interrupts_leaves_no_pending_build() -> None:
    tree = WorkTree()
    runner = HangsFirstBuild()
    checking: list[asyncio.Future[Reply]] = []

    async def builds_aside(call: Call) -> TurnEndReason:
        await call("get_task")
        checking.append(asyncio.ensure_future(call("run_check", step=BUILD.name)))
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    agent_run = build_test_run(builds_aside, runner, tree)
    running = asyncio.create_task(agent_run.run(None, ".", place=RUN_PLACE))
    await asyncio.wait_for(runner.began.wait(), 5)
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    ended = await asyncio.wait_for(checking[0], 5)

    assert ended == Reply("The run ended before the check finished.", is_error=True)
    assert [entry.call_id for entry in agent_run._run_window.window.entries] == ["test", "build-2"]


async def test_a_build_check_refused_before_its_start_arrives_takes_no_later_build_run() -> None:
    tree = WorkTree()
    runs: list[AgentRun] = []
    replies: list[Reply] = []

    async def refuses_build_before_its_start(event: Event) -> None:
        # Published before the stream reports the build's start: the call is answered first.
        if isinstance(event, AssistantMessage):
            replies.append(await runs[0].handle("run_check", {"step": BUILD.name}))

    async def tests_then_builds(call: Call) -> TurnEndReason:
        await call("get_task")
        await runs_tests_then_build(call)
        return "completed"

    runs.append(
        build_test_run(
            tests_then_builds,
            Steps(True, True, True, True),
            tree,
            publish=refuses_build_before_its_start,
        )
    )
    await asyncio.wait_for(runs[0].run(None, ".", place=RUN_PLACE), 5)

    assert [reply.is_error for reply in replies] == [True]
    assert builds_before_tests(runs[0]._run_window.window) == []
    assert await reusable(runs[0]._run_window.window, tree) <= 1


async def test_cancelling_a_later_test_check_keeps_the_running_tests_start() -> None:
    tree = WorkTree()
    runner = HoldsFirstTest()

    async def cancels_second_test(call: Call) -> TurnEndReason:
        await call("get_task")
        testing = asyncio.ensure_future(call("run_check", step=TEST.name))
        await asyncio.wait_for(runner.began.wait(), 5)
        building = asyncio.ensure_future(call("run_check", step=BUILD.name))
        retesting = asyncio.ensure_future(call("run_check", step=TEST.name))
        await quiet_within(1)  # Both queued behind the running test.
        retesting.cancel()
        await asyncio.gather(retesting, return_exceptions=True)
        runner.released.set()
        await asyncio.wait_for(asyncio.gather(testing, building), 5)
        await call("complete_task", summary="done")
        return "completed"

    stream = (
        started_check("test-a", TEST),
        started_check("build", BUILD),
        started_check("test-b", TEST),
    )
    agent_run = build_test_run(cancels_second_test, runner, tree, stream)
    await asyncio.wait_for(agent_run.run(None, ".", place=RUN_PLACE), 5)

    window = agent_run._run_window.window
    assert [(entry.call_id, entry.position, entry.run is not None) for entry in window.entries] == [
        ("test-a", 0, True),
        ("build", 1, True),
    ]
    assert await reusable(window, tree) <= 1


async def test_a_build_check_run_before_its_start_arrives_lands_on_its_own_entry() -> None:
    tree = WorkTree()
    runs: list[AgentRun] = []
    replies: list[Reply] = []

    async def builds_before_its_start(event: Event) -> None:
        # Published before the stream reports the build's start: the call is answered first.
        if isinstance(event, AssistantMessage) and not replies:
            await runs[0].handle("get_task", {})
            replies.append(await runs[0].handle("run_check", {"step": BUILD.name}))

    async def tests_then_builds(call: Call) -> TurnEndReason:
        await runs_tests_then_build(call)
        return "completed"

    runs.append(
        build_test_run(
            tests_then_builds,
            Steps(*(True,) * 6),
            tree,
            publish=builds_before_its_start,
        )
    )
    await asyncio.wait_for(runs[0].run(None, ".", place=RUN_PLACE), 5)

    window = runs[0]._run_window.window
    assert [reply.is_error for reply in replies] == [False]
    assert [(entry.call_id, entry.position, entry.run is not None) for entry in window.entries] == [
        ("build-1", 0, True),
        ("test", 1, True),
        ("build-2", 2, True),
    ]
    assert window.held == {}


NUMBERED = VerificationStep(name="1", command=("make",))
"""A step whose name a non-string step argument would turn into if read as a string."""


async def test_a_check_naming_a_non_string_step_is_refused_and_its_ticket_retired() -> None:
    replies: list[Reply] = []

    async def checks_a_number(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append(await call("run_check", step=1))
        await call("complete_task", summary="done")
        return "completed"

    desk, _ = build_desk(ignore, checks_a_number, task_checks=(NUMBERED,))
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore)
    verifier = Verifier(Verification(Steps(True)), lambda: (NUMBERED,), tasks, ignore)
    verifier.images = local_step_images()
    agent_run = AgentRun(task_id, tasks, verifier, desk)
    await asyncio.wait_for(agent_run.run(None, ".", place=RUN_PLACE), 5)

    window = agent_run._run_window.window
    assert replies == [Reply(unknown_step((NUMBERED.name,)), is_error=True)]
    assert (window.calls, window.owed) == ({"": 1}, frozenset({CheckTicket("", 0)}))
    assert (window.entries, window.held) == ((), {})


async def test_a_claim_with_a_non_string_summary_claims_an_empty_summary_ticketed_as_none() -> None:
    async def claims_a_number(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("complete_task", summary=5)
        return "completed"

    desk, _ = build_desk(ignore, claims_a_number, task_checks=(STEP,))
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore)
    verifier = Verifier(Verification(Steps(True)), lambda: (STEP,), tasks, ignore)
    verifier.images = local_step_images()
    agent_run = AgentRun(task_id, tasks, verifier, desk)
    outcome = await asyncio.wait_for(agent_run.run(None, ".", place=RUN_PLACE), 5)

    assert outcome.summaries == ("",)
    assert agent_run._run_window.window.claims == {None: 1}
