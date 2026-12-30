import asyncio
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.background_reports import FindingsReporter
from orbit.agent.application.background_runs import BackgroundRuns
from orbit.agent.application.ports import RoundEnd, RoundRequest, RoundStart
from orbit.agent.domain.background_findings import NO_FINDINGS, FindingsRead
from orbit.agent.domain.background_tests import Readiness, UseState, find_use_state
from orbit.agent.domain.verification import CheckSet, VerificationStep
from orbit.agent.external.git_tree import GitCoderTree
from orbit.protocol import (
    PLANNER_ORIGIN,
    Event,
    MessageSent,
    TaskChanged,
    TaskSpec,
    TaskState,
    Usage,
)
from orbit.tracing import NoTelemetry

WORKSPACES = 4
TASKS = 300
NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
OPENED = NOW - timedelta(hours=2)
MUTATION = CheckSet("mutation", (VerificationStep("Mutation", ("mutate",)),), background="on")
MESSAGE = MessageSent(command_id="c1", agent="planner", text="Go on.")
RUNNING = TaskState(
    id="0", task=TaskSpec(prompt="Add the parser."), status="running", origin=PLANNER_ORIGIN
)


def _make_board() -> tuple[TaskState, ...]:
    ended = tuple(
        TaskState(
            id=str(number),
            task=TaskSpec(prompt="Add the parser."),
            status="completed",
            origin=PLANNER_ORIGIN,
            ended_at=OPENED + timedelta(seconds=number),
        )
        for number in range(1, TASKS)
    )
    return (RUNNING, *ended)


def _run_git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _make_repository(root: Path) -> Path:
    root.mkdir()
    _run_git(root, "init", "-q", "-b", "main")
    _run_git(root, "config", "user.name", "Bench")
    _run_git(root, "config", "user.email", "bench@example.com")
    _run_git(root, "commit", "-q", "--allow-empty", "-m", "Start")
    return root


class _Workspace:
    """A served workspace whose board holds :data:`TASKS` tasks, one running, its branch read
    from a real repository and its rounds held until cancelled; :attr:`looks` counts the looks
    at its use."""

    def __init__(self, workspace_id: str, root: Path) -> None:
        self._workspace_id = workspace_id
        self._tree = GitCoderTree(str(root))
        self._board = _make_board()
        self.looks = 0

    @property
    def workspace_id(self) -> str:
        return self._workspace_id

    def find_background_sets(self) -> tuple[CheckSet, ...]:
        return (MUTATION,)

    def find_background_readiness(self) -> Readiness:
        return "ready"

    def find_use_state(self) -> UseState:
        self.looks += 1
        return find_use_state(NOW, OPENED, None, self._board)

    async def find_branch_commit(self) -> str:
        return await self._tree.base_commit()

    async def run_background_round(
        self, request: RoundRequest, started: Callable[[RoundStart], None]
    ) -> RoundEnd:
        await asyncio.Event().wait()
        raise AssertionError

    async def read_findings(self, set_name: str) -> FindingsRead:
        return NO_FINDINGS

    @property
    def findings_reporter(self) -> FindingsReporter:
        raise AssertionError

    def note(self, message: str) -> None: ...

    def publish(self, event: Event) -> None: ...


async def _wait_for_looks(workspace: _Workspace, looks: int) -> None:
    while workspace.looks < looks:
        await asyncio.sleep(0)


async def _hear(runs: BackgroundRuns, workspaces: list[_Workspace], usage: Event) -> None:
    last = workspaces[-1]
    looks = last.looks + 2
    for each in workspaces:
        runs.hear(each.workspace_id, usage)
    runs.hear(last.workspace_id, MESSAGE)
    await asyncio.wait_for(_wait_for_looks(last, looks), 5)


async def _sleep(length: timedelta) -> None:
    await asyncio.Event().wait()


def test_hearing_a_turns_usage_in_every_workspace_and_a_message_in_one(
    benchmark: BenchmarkFixture, tmp_path: Path
) -> None:
    workspaces = [
        _Workspace(f"w{number}", _make_repository(tmp_path / f"w{number}"))
        for number in range(WORKSPACES)
    ]
    usage = TaskChanged(task=RUNNING.model_copy(update={"usage": Usage(input_tokens=5)}))
    loop = asyncio.new_event_loop()
    runs = BackgroundRuns(lambda: workspaces, lambda: NOW, _sleep, NoTelemetry())

    async def start() -> None:
        runs.start()
        await asyncio.wait_for(_wait_for_looks(workspaces[-1], 2), 5)
        await _hear(runs, workspaces, TaskChanged(task=RUNNING))

    try:
        loop.run_until_complete(start())
        benchmark(lambda: loop.run_until_complete(_hear(runs, workspaces, usage)))
    finally:
        loop.run_until_complete(runs.close())
        loop.close()

    assert workspaces[0].looks < workspaces[-1].looks
