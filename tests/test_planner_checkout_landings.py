import json
import sys
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, RunningProcess, Spawner, SpawnOptions
from orbit.agent.application.workspace_host import UNREGISTERED_WORKSPACE
from orbit.agent.domain.runner_networks import KIRO_MCP_PORT
from orbit.agent.domain.runtimes import KIRO
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.kiro_acp_runner import KiroAcpRunner
from orbit.agent.external.kiro_agents import KiroAgentFiles
from orbit.agent.external.kiro_forwarding import KiroForwarding
from orbit.protocol import PLANNER, TurnEndReason, TurnFinished
from orbit.tracing import NoTelemetry
from tests.agent_fakes import ROLES, Call, FakeTree, plan, session_for
from tests.fake_acp import read_calls
from tests.fake_busybox import LISTENS
from tests.git_repo import commit_file, git
from tests.spawner_fakes import MovedSpawner

FAKE_ACP = Path(__file__).parent / "fake_acp.py"
FAKE_BUSYBOX = Path(__file__).parent / "fake_busybox.py"

pytestmark = pytest.mark.usefixtures("git_identity")

LANDED = "landed.txt"
LANDED_TEXT = "landed\n"


def read_landed(state: Path) -> str | None:
    found = sorted((state / "checkouts" / UNREGISTERED_WORKSPACE).glob(f"checkout-*/{LANDED}"))
    return found[0].read_text() if found else None


def on_repository(repo: Path, state: Path) -> tuple[FakeTree, HabitatCheckouts]:
    mirror = GitMirror(state, UNREGISTERED_WORKSPACE, str(repo))
    tree = FakeTree()
    tree.base = git(repo, "rev-parse", "HEAD")
    checkouts = HabitatCheckouts(GitCheckouts(state, lambda _: mirror), str(mirror.path))
    return tree, checkouts


def land(repo: Path, tree: FakeTree) -> None:
    commit_file(repo, LANDED, LANDED_TEXT, "Land a task.")
    tree.base = git(repo, "rev-parse", "HEAD")


async def test_the_planners_next_turn_reads_a_file_a_task_landed_after_its_first(
    repo: Path, state: Path
) -> None:
    tree, checkouts = on_repository(repo, state)
    seen: list[str | None] = []

    async def reads(call: Call) -> TurnEndReason:
        seen.append(read_landed(state))
        return "completed"

    session, _, launcher = session_for(tree=tree, habitat_checkouts=checkouts)
    launcher.planner_turns = [reads, reads]
    await plan(session, "Plan.")
    land(repo, tree)
    await plan(session, "Review the phase.")
    await session.close()

    assert seen == [None, LANDED_TEXT]


class ReadingSpawner(MovedSpawner):
    """A :class:`MovedSpawner` noting in :attr:`seen` what the planner's checkout holds of the
    landed file as each Kiro process starts."""

    def __init__(self, cwd: str, state: Path) -> None:
        super().__init__(cwd)
        self.state = state
        self.seen: list[str | None] = []

    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[RunningProcess]:
        if str(FAKE_ACP) in command:
            self.seen.append(read_landed(self.state))
        return super().spawn(command, place, options)


def kiro_runner(tmp_path: Path, spawner: Spawner) -> tuple[KiroAcpRunner, Path]:
    agents_dir = tmp_path / "agents"
    scenario = tmp_path / "scenario.json"
    scenario.write_text(json.dumps({"transcript": "plain.jsonl", "agents_dir": str(agents_dir)}))
    forwarding = KiroForwarding((sys.executable, str(FAKE_BUSYBOX), LISTENS), KIRO_MCP_PORT)
    runner = KiroAcpRunner(
        telemetry=NoTelemetry(),
        command=(sys.executable, str(FAKE_ACP), str(scenario)),
        files=KiroAgentFiles(agents_dir),
        spawner=spawner,
        forwarding=forwarding,
    )
    return runner, scenario


def read_session_cwd(call: dict[str, Any]) -> str:
    [cwd] = [
        message["params"]["cwd"]
        for message in call["received"]
        if message.get("method") in {"session/new", "session/load"}
    ]
    return str(cwd)


async def test_the_planners_next_turn_on_kiro_reads_the_landed_file_in_its_resumed_session(
    repo: Path, state: Path, tmp_path: Path
) -> None:
    tree, checkouts = on_repository(repo, state)
    spawner = ReadingSpawner(str(tmp_path), state)
    runner, scenario = kiro_runner(tmp_path, spawner)
    roles = {**ROLES, PLANNER: ROLES[PLANNER].model_copy(update={"runtime": KIRO})}
    session, _, _ = session_for(
        roles=roles, launchers={KIRO: runner}, tree=tree, habitat_checkouts=checkouts
    )
    await plan(session, "Plan.")
    land(repo, tree)
    scenario.write_text(
        json.dumps({"transcript": "resume-second.jsonl", "agents_dir": str(tmp_path / "agents")})
    )

    answered = await plan(session, "Review the phase.")
    await session.close()

    first, second = read_calls(scenario)
    assert spawner.seen == [None, LANDED_TEXT]
    assert [message.get("method") for message in second["received"]][:2] == [
        "initialize",
        "session/load",
    ]
    assert read_session_cwd(second) == read_session_cwd(first)
    assert [event.reason for event in answered if isinstance(event, TurnFinished)] == ["completed"]
