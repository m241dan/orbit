import asyncio

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.ports import (
    CheckoutFailed,
    ContainerPlace,
    Publish,
    Reply,
    StepRunner,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.domain.added_checks import WorkChecks
from orbit.agent.domain.agent_task import word_unknown_step
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import (
    CheckEntry,
    CheckRun,
    CheckTicket,
    CheckWindow,
    count_reusable_steps,
)
from orbit.agent.domain.trees import NotTaken, Tree
from orbit.agent.domain.unchecked_work import word_steps_unlisted
from orbit.agent.domain.verification import StepKilled, StepOutcome, StepPassed, VerificationStep
from orbit.execution import ignore_awaited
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


CHECK_STARTED = ToolCallStarted(
    turn_id="agent-1",
    agent_id="agent-1",
    call_id="check",
    name="mcp__orbit__run_check",
    arguments={"step": STEP.name},
)

KILLED = StepKilled("Killed")

SYNC_FAILURE = "fatal: cannot lock ref 'refs/heads/main'"


class WorkTree(FakeTree):
    def __init__(self) -> None:
        super().__init__()
        self.content = "original"
        self.created: set[str] = set()

    async def untracked(self) -> frozenset[str]:
        return frozenset(self.created)

    async def write_tree(self, root: str) -> str:
        ignored = set().union(*self.ignored)
        return " ".join([self.content, *sorted(self.created - ignored)])


async def checks_then_claims(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("run_check", step=STEP.name)
    await call("complete_task", summary="done")
    return "completed"


async def window_after(
    verification: Verification, tree: FakeTree | None = None, *stream: Event
) -> CheckWindow:
    desk, launcher = build_desk(ignore_awaited, checks_then_claims, task_checks=(STEP,))
    launcher.streams = [stream]
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore_awaited)
    verifier = Verifier(verification, lambda: (STEP,), tasks, ignore_awaited, tree)
    verifier.images = local_step_images()
    agent_run = AgentRun(task_id, tasks, verifier, desk)
    await asyncio.wait_for(agent_run.run(NotTaken(), ".", place=RUN_PLACE), 5)
    return agent_run._run_window.window


def recorded(window: CheckWindow) -> CheckRun:
    [entry] = window.entries
    assert entry.run is not None
    return entry.run


async def test_a_passing_step_that_changes_nothing_records_a_pass_on_equal_trees() -> None:
    tree = WorkTree()
    verification = Verification(Steps(True, True), tree.write_tree)

    run = recorded(await window_after(verification, tree, CHECK_STARTED))

    assert run == CheckRun(
        step=STEP.name,
        command=STEP.command,
        result="passed",
        tree_before="original",
        tree_after="original",
        environment=LOCAL_ENVIRONMENT,
    )


async def test_a_step_that_rewrites_a_tracked_file_records_unequal_trees() -> None:
    tree = WorkTree()

    async def formats(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        tree.content = "formatted"
        return StepPassed("reformatted")

    run = recorded(await window_after(Verification(formats, tree.write_tree), tree, CHECK_STARTED))

    assert (run.result, run.tree_before, run.tree_after) == (
        "passed",
        "original",
        "formatted",
    )


async def test_a_step_that_creates_an_untracked_file_records_equal_trees() -> None:
    tree = WorkTree()

    async def creates(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        tree.created.add("coverage.xml")
        return StepPassed("all good")

    run = recorded(await window_after(Verification(creates, tree.write_tree), tree, CHECK_STARTED))

    assert run.tree_before == run.tree_after == "original"


async def test_a_failing_step_records_a_failed_run() -> None:
    tree = WorkTree()
    verification = Verification(Steps(False, True), tree.write_tree)

    run = recorded(await window_after(verification, tree, CHECK_STARTED))

    assert run.result == "failed"


async def test_a_step_killed_every_time_records_a_failed_run() -> None:
    tree = WorkTree()
    verification = Verification(Steps(KILLED, KILLED, KILLED, True), tree.write_tree)

    run = recorded(await window_after(verification, tree, CHECK_STARTED))

    assert run.result == "failed"


async def test_a_killed_step_retried_into_a_pass_records_one_passing_run() -> None:
    tree = WorkTree()
    verification = Verification(Steps(KILLED, True, True), tree.write_tree)

    run = recorded(await window_after(verification, tree, CHECK_STARTED))

    assert run.result == "passed"


async def test_without_workspace_fingerprinting_the_run_records_no_trees() -> None:
    run = recorded(await window_after(Verification(Steps(True, True)), WorkTree(), CHECK_STARTED))

    assert (run.result, run.tree_before, run.tree_after) == ("passed", NotTaken(), NotTaken())


async def test_a_check_whose_start_the_stream_never_reported_leaves_the_window_without_a_run() -> (
    None
):
    tree = WorkTree()

    window = await window_after(Verification(Steps(True, True), tree.write_tree), tree)

    assert window.entries == ()


BUILD = VerificationStep(name="build", command=("make",))
TEST = VerificationStep(name="test", command=("pytest",))


def started_check(call_id: str, step: VerificationStep) -> ToolCallStarted:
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


class HangsFirstTest:
    """A step runner whose first ``test`` runs until it's stopped, setting ``began`` once it's
    running, and whose other steps pass."""

    def __init__(self) -> None:
        self.began = asyncio.Event()

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step == TEST and not self.began.is_set():
            self.began.set()
            await asyncio.Event().wait()
        return StepPassed("all good")


def build_test_run(
    script: Script,
    runner: StepRunner,
    tree: WorkTree,
    stream: tuple[Event, ...] = BUILD_TEST_BUILD,
    publish: Publish = ignore_awaited,
) -> AgentRun:
    desk, launcher = build_desk(publish, script, task_checks=(BUILD, TEST))
    launcher.streams = [stream]
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore_awaited)
    verification = Verification(runner, tree.write_tree)
    verifier = Verifier(verification, lambda: (BUILD, TEST), tasks, ignore_awaited, tree)
    verifier.images = local_step_images()
    return AgentRun(task_id, tasks, verifier, desk)


async def reusable(window: CheckWindow, tree: WorkTree) -> int:
    return count_reusable_steps(
        window, (BUILD, TEST), await tree.write_tree("."), LOCAL_ENVIRONMENT
    ).reused


def builds_before_tests(window: CheckWindow) -> list[CheckEntry]:
    test = next(entry.position for entry in window.entries if entry.step == TEST.name)
    return [e for e in window.entries if e.step == BUILD.name and e.position < test]


async def runs_tests_then_build(call: Call) -> None:
    await call("run_check", step=TEST.name)
    await call("run_check", step=BUILD.name)
    await call("complete_task", summary="done")


async def test_a_refused_build_check_takes_no_later_build_run() -> None:
    tree = WorkTree()

    async def refused_first(call: Call) -> TurnEndReason:
        await call("run_check", step=BUILD.name)
        await call("get_task")
        await runs_tests_then_build(call)
        return "completed"

    agent_run = build_test_run(refused_first, Steps(True, True, True, True), tree)
    await asyncio.wait_for(agent_run.run(NotTaken(), ".", place=RUN_PLACE), 5)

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
    await asyncio.wait_for(agent_run.run(NotTaken(), ".", place=RUN_PLACE), 5)

    window = agent_run._run_window.window
    assert builds_before_tests(window) == []
    assert await reusable(window, tree) <= 1
    assert CheckTicket(BUILD.name, 0) not in window.owed
    assert CheckTicket(BUILD.name, 0) not in window.held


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
    running = asyncio.create_task(agent_run.run(NotTaken(), ".", place=RUN_PLACE))
    await asyncio.wait_for(runner.began.wait(), 5)
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    ended = await asyncio.wait_for(checking[0], 5)

    window = agent_run._run_window.window
    assert ended == Reply("The run ended before the check finished.", is_error=True)
    assert [entry.call_id for entry in window.entries] == ["test", "build-2"]
    assert window.held == {}
    assert CheckTicket(BUILD.name, 0) not in window.owed


async def test_a_build_check_refused_before_its_start_arrives_takes_no_later_build_run() -> None:
    tree = WorkTree()
    runs: list[AgentRun] = []
    replies: list[Reply] = []

    async def refuses_build_before_its_start(event: Event) -> None:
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
    await asyncio.wait_for(runs[0].run(NotTaken(), ".", place=RUN_PLACE), 5)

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
        await quiet_within(1)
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
    await asyncio.wait_for(agent_run.run(NotTaken(), ".", place=RUN_PLACE), 5)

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
    await asyncio.wait_for(runs[0].run(NotTaken(), ".", place=RUN_PLACE), 5)

    window = runs[0]._run_window.window
    assert [reply.is_error for reply in replies] == [False]
    assert [(entry.call_id, entry.position, entry.run is not None) for entry in window.entries] == [
        ("build-1", 0, True),
        ("test", 1, True),
        ("build-2", 2, True),
    ]
    assert window.held == {}


PASS_STARTED = ToolCallStarted(
    turn_id="agent-1",
    agent_id="agent-1",
    call_id="pass",
    name="mcp__orbit__run_check",
    arguments={},
)


async def test_a_pass_the_agent_cancels_retires_its_ticket_and_records_nothing() -> None:
    tree = WorkTree()
    runner = HangsFirstTest()

    async def cancels_pass(call: Call) -> TurnEndReason:
        await call("get_task")
        passing = asyncio.ensure_future(call("run_check"))
        await asyncio.wait_for(runner.began.wait(), 5)
        passing.cancel()
        await asyncio.gather(passing, return_exceptions=True)
        await runs_tests_then_build(call)
        return "completed"

    stream = (PASS_STARTED, started_check("test", TEST), started_check("build", BUILD))
    agent_run = build_test_run(cancels_pass, runner, tree, stream)
    await asyncio.wait_for(agent_run.run(NotTaken(), ".", place=RUN_PLACE), 5)

    window = agent_run._run_window.window
    assert [(entry.call_id, entry.step) for entry in window.entries] == [
        ("test", TEST.name),
        ("build", BUILD.name),
    ]
    assert all(entry.run is not None for entry in window.entries)
    assert CheckTicket("", 0) not in window.owed
    assert CheckTicket("", 0) not in window.held


async def test_a_pass_the_runs_end_interrupts_replies_so_and_records_nothing() -> None:
    tree = WorkTree()
    runner = HangsFirstTest()
    checking: list[asyncio.Future[Reply]] = []

    async def passes_aside(call: Call) -> TurnEndReason:
        await call("get_task")
        checking.append(asyncio.ensure_future(call("run_check")))
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    stream = (PASS_STARTED, started_check("test", TEST))
    agent_run = build_test_run(passes_aside, runner, tree, stream)
    running = asyncio.create_task(agent_run.run(NotTaken(), ".", place=RUN_PLACE))
    await asyncio.wait_for(runner.began.wait(), 5)
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    ended = await asyncio.wait_for(checking[0], 5)

    window = agent_run._run_window.window
    assert ended == Reply("The run ended before the check finished.", is_error=True)
    assert [entry.call_id for entry in window.entries] == ["test"]
    assert window.held == {}


async def test_a_pass_whose_second_step_is_killed_records_a_pass_then_a_failure() -> None:
    tree = WorkTree()

    async def passes(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("run_check")
        await call("complete_task", summary="done")
        return "completed"

    runner = Steps(True, KILLED, KILLED, KILLED, True, True)
    agent_run = build_test_run(passes, runner, tree, (PASS_STARTED,))
    await asyncio.wait_for(agent_run.run(NotTaken(), ".", place=RUN_PLACE), 5)

    window = agent_run._run_window.window
    assert [
        (entry.call_id, entry.part, entry.run and (entry.run.step, entry.run.result))
        for entry in window.entries
    ] == [
        ("pass", 0, (BUILD.name, "passed")),
        ("pass", 1, (TEST.name, "failed")),
    ]


class FormatsBuild:
    """A step runner whose ``build`` reformats the tree, and whose other steps pass."""

    def __init__(self, tree: WorkTree) -> None:
        self.tree = tree

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step == BUILD:
            self.tree.content = "formatted"
        return StepPassed("all good")


async def build_trees_after(script: Script, stream: tuple[Event, ...]) -> tuple[Tree, Tree]:
    tree = WorkTree()
    agent_run = build_test_run(script, FormatsBuild(tree), tree, stream)
    await asyncio.wait_for(agent_run.run(NotTaken(), ".", place=RUN_PLACE), 5)
    [run] = [
        entry.run
        for entry in agent_run._run_window.window.entries
        if entry.run is not None and entry.run.step == BUILD.name
    ]
    return run.tree_before, run.tree_after


async def test_a_single_step_check_and_a_pass_record_the_same_trees_for_a_step() -> None:
    async def builds(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("run_check", step=BUILD.name)
        await call("complete_task", summary="done")
        return "completed"

    async def passes(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("run_check")
        await call("complete_task", summary="done")
        return "completed"

    single = await build_trees_after(builds, (started_check("build", BUILD),))
    passed = await build_trees_after(passes, (PASS_STARTED,))

    assert single == passed == ("original", "formatted")


NUMBERED = VerificationStep(name="1", command=("make",))


async def test_a_check_naming_a_non_string_step_is_refused_and_its_ticket_retired() -> None:
    replies: list[Reply] = []

    async def checks_a_number(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append(await call("run_check", step=1))
        await call("complete_task", summary="done")
        return "completed"

    desk, _ = build_desk(ignore_awaited, checks_a_number, task_checks=(NUMBERED,))
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore_awaited)
    verifier = Verifier(Verification(Steps(True)), lambda: (NUMBERED,), tasks, ignore_awaited)
    verifier.images = local_step_images()
    agent_run = AgentRun(task_id, tasks, verifier, desk)
    await asyncio.wait_for(agent_run.run(NotTaken(), ".", place=RUN_PLACE), 5)

    window = agent_run._run_window.window
    assert replies == [Reply(word_unknown_step((NUMBERED.name,)), is_error=True)]
    assert (window.calls, window.owed) == ({"": 1}, frozenset({CheckTicket("", 0)}))
    assert (window.entries, window.held) == ((), {})


async def test_a_claim_with_a_non_string_summary_claims_an_empty_summary_ticketed_as_none() -> None:
    async def claims_a_number(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("complete_task", summary=5)
        return "completed"

    desk, _ = build_desk(ignore_awaited, claims_a_number, task_checks=(STEP,))
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore_awaited)
    verifier = Verifier(Verification(Steps(True)), lambda: (STEP,), tasks, ignore_awaited)
    verifier.images = local_step_images()
    agent_run = AgentRun(task_id, tasks, verifier, desk)
    outcome = await asyncio.wait_for(agent_run.run(NotTaken(), ".", place=RUN_PLACE), 5)

    assert outcome.summaries == ("",)
    assert agent_run._run_window.window.claims == {None: 1}


async def test_a_check_whose_work_git_cant_read_is_refused_and_its_ticket_retired() -> None:
    replies: list[Reply] = []

    async def checks(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append(await call("run_check", step=STEP.name))
        await call("complete_task", summary="done")
        return "completed"

    async def fails_to_read(root: str) -> WorkChecks:
        raise CheckoutFailed(SYNC_FAILURE)

    desk, _ = build_desk(ignore_awaited, checks, task_checks=(STEP,))
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore_awaited)
    verifier = Verifier(Verification(Steps(True)), lambda: (STEP,), tasks, ignore_awaited)
    verifier.images = local_step_images()
    agent_run = AgentRun(task_id, tasks, verifier, desk)
    verifier.work_checks = fails_to_read
    await asyncio.wait_for(agent_run.run(NotTaken(), ".", place=RUN_PLACE), 5)

    window = agent_run._run_window.window
    assert replies == [Reply(word_steps_unlisted(SYNC_FAILURE), is_error=True)]
    assert window.owed == frozenset({CheckTicket(STEP.name, 0)})
