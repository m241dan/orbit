"""The check window's runs: each of an agent's run_check calls whose start the stream reported
records how the step came out and the tree before and after it."""

import asyncio

from orbit.agent import Verification, VerificationStep
from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import StepKilled, StepOutcome, StepPassed
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import HOST_ENVIRONMENT, CheckRun, CheckWindow
from orbit.protocol import Event, TaskSpec, ToolCallStarted, TurnEndReason
from tests.agent_fakes import STEP, Call, FakeTree, Steps, agents_for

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
    agents, launcher = agents_for(checks_then_claims, task_checks=(STEP,))
    launcher.streams = [stream]
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore)
    verifier = Verifier(verification, lambda: (STEP,), tasks, ignore, tree)
    agent_run = AgentRun(task_id, tasks, verifier, AgentDesk(agents, ignore))
    await asyncio.wait_for(agent_run.run(None, "."), 5)
    return agent_run.check_window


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
        environment=HOST_ENVIRONMENT,
    )


async def test_a_step_that_rewrites_a_tracked_file_records_unequal_trees() -> None:
    tree = WorkTree()

    async def formats(step: VerificationStep, root: str) -> StepOutcome:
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

    async def creates(step: VerificationStep, root: str) -> StepOutcome:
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
