import asyncio
from dataclasses import dataclass
from functools import partial

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.claude_cli import ClaudeCliRunner
from orbit.agent.external.kiro_acp_runner import KiroAcpRunner
from orbit.protocol import Event, Notice, TaskSpec, ToolCallFinished, ToolCallStarted, TurnEndReason
from orbit.tracing import AttributeValue, use_span
from tests.agent_fakes import RUN_PLACE, STEP, FakeHost, Steps, build_desk, local_step_images
from tests.claim_fakes import (
    Call,
    FakeLiveProcesses,
    FedLauncher,
    Feed,
    Watch,
    completion,
    started,
)
from tests.habitat_fakes import EventSpan

LINT = VerificationStep(name="Lint", command=("ruff", "check"))
CHECKS = (STEP, LINT)

CLAUDE_READ_ONLY = (
    "Read",
    "Grep",
    "Glob",
    "TodoWrite",
    "TaskCreate",
    "TaskGet",
    "TaskUpdate",
    "TaskList",
)
KIRO_READ_ONLY = (
    "read",
    "fs_read",
    "glob",
    "grep",
    "read_file",
    "list_directory",
    "file_search",
    "grep_search",
)
FOREIGN_TOOLS = ("Bash", "Edit", "Write", "Task", "Agent", "Frobnicate")


class Tree:
    async def __call__(self, root: str) -> str:
        return "edited"


def tool_call(tool: str) -> tuple[Event, Event]:
    return (
        ToolCallStarted(
            turn_id="agent-1", agent_id="agent-1", call_id=tool, name=tool, arguments={}
        ),
        ToolCallFinished(turn_id="agent-1", agent_id="agent-1", call_id=tool, output=""),
    )


@dataclass(frozen=True)
class Turn:
    """A turn that opens with ``opening``, runs ``checks``, a no-step pass when empty, then
    reports ``after`` before claiming, with a launcher whose ``read_only_tools`` they are."""

    read_only_tools: tuple[str, ...]
    after: tuple[Event, ...] = ()
    opening: tuple[Event, ...] = ()
    checks: tuple[VerificationStep, ...] = ()


@dataclass(frozen=True)
class Verified:
    runs: list[str]
    notes: list[str]
    reuse: dict[str, AttributeValue]


async def run_checks(call: Call, feed: Feed, checks: tuple[VerificationStep, ...]) -> None:
    if not checks:
        feed(started("pass", "run_check"))
        await call("run_check")
    for number, step in enumerate(checks):
        feed(started(f"check-{number}", "run_check", step=step.name))
        await call("run_check", step=step.name)


async def verify(turn: Turn, *results: bool) -> Verified:
    async def plays(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
        for event in turn.opening:
            feed(event)
        await call("get_task")
        await run_checks(call, feed, turn.checks)
        for event in turn.after:
            feed(event)
        feed(completion())
        await call("complete_task", summary="done")
        return "completed"

    events: list[Event] = []

    async def publish(event: Event) -> None:
        events.append(event)

    watch = Watch()
    host = FakeHost()
    launcher = FedLauncher(host, plays, watch)
    launcher.read_only_tools = turn.read_only_tools
    live = FakeLiveProcesses()
    desk, _ = build_desk(
        publish,
        host=host,
        task_checks=CHECKS,
        launchers={CLAUDE: launcher},
        container_scanner=lambda container_id: partial(live, container_id),
    )
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, publish)
    steps = Steps(*results)
    verifier = Verifier(Verification(steps, Tree()), lambda: CHECKS, tasks, publish)
    verifier.images = local_step_images()
    run = watch.run = AgentRun(task_id, tasks, verifier, desk)
    with use_span(EventSpan("task")) as span:
        await asyncio.wait_for(run.run("base", ".", place=RUN_PLACE), 10)
    notes = [event.message for event in events if isinstance(event, Notice)]
    reuse = {key: value for key, value in span.attributes.items() if "reuse" in key}
    return Verified(steps.runs, notes, reuse)


def reused_every_step(verified: Verified) -> bool:
    return verified.runs == [STEP.name, LINT.name] and "Reused 2 of 2 checks." in verified.notes


def test_the_launchers_name_their_read_only_tools() -> None:
    assert set(ClaudeCliRunner.read_only_tools) == set(CLAUDE_READ_ONLY)
    assert set(KiroAcpRunner.read_only_tools) == set(KIRO_READ_ONLY)


@pytest.mark.parametrize("tool", CLAUDE_READ_ONLY)
async def test_a_claude_read_only_tool_after_a_pass_has_every_step_reused(tool: str) -> None:
    verified = await verify(Turn(CLAUDE_READ_ONLY, after=tool_call(tool)), True, True)

    assert reused_every_step(verified)


async def test_a_read_only_tool_after_single_step_checks_has_every_step_reused() -> None:
    turn = Turn(CLAUDE_READ_ONLY, after=tool_call("Read"), checks=CHECKS)

    verified = await verify(turn, True, True)

    assert reused_every_step(verified)


@pytest.mark.parametrize("tool", KIRO_READ_ONLY)
async def test_a_kiro_read_only_tool_after_a_pass_has_every_step_reused(tool: str) -> None:
    verified = await verify(Turn(KIRO_READ_ONLY, after=tool_call(tool)), True, True)

    assert reused_every_step(verified)


@pytest.mark.parametrize("tool", FOREIGN_TOOLS)
async def test_any_other_tool_after_a_pass_has_every_step_run_again(tool: str) -> None:
    verified = await verify(Turn(CLAUDE_READ_ONLY, after=tool_call(tool)), *[True] * 4)

    assert verified.runs == [STEP.name, LINT.name, STEP.name, LINT.name]
    assert verified.reuse["orbit.verify.reuse"] == "window_empty"
    assert verified.reuse["orbit.verify.reuse_detail"] == tool


async def test_a_turn_opening_with_a_read_only_tool_reuses_nothing() -> None:
    verified = await verify(Turn(CLAUDE_READ_ONLY, opening=tool_call("Read")), *[True] * 4)

    assert verified.runs == [STEP.name, LINT.name, STEP.name, LINT.name]
    assert verified.reuse["orbit.verify.reuse"] == "no_baseline"
    assert verified.reuse["orbit.verify.reuse_detail"] == "Read"
