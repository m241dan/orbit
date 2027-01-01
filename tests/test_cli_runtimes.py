import json
import os
import sys
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from orbit.agent.application.ports import (
    AgentLauncher,
    ContainerPlace,
    RunningProcess,
    SpawnOptions,
)
from orbit.agent.domain.kiro_forwarder import BUSYBOX
from orbit.agent.domain.roles import Role
from orbit.agent.domain.runtimes import CLAUDE, KIRO
from orbit.agent.external.claude_cli import ClaudeCliRunner
from orbit.agent.external.cli_turns import RunnerWiring
from orbit.agent.external.kiro_acp_runner import DESCRIPTION as KIRO_DESCRIPTION
from orbit.agent.external.kiro_acp_runner import KiroAcpRunner
from orbit.agent.external.runtimes import (
    RUNNERS,
    describe_runtimes,
    list_full_model_ids,
    list_runtime_capabilities,
)
from orbit.cli.runtimes import build_launcher, build_runtimes
from orbit.protocol import CODER, PLANNER
from orbit.telemetry import AgentCollector
from orbit.tracing import NoTelemetry, RecordName
from tests.agent_fakes import ROLES
from tests.cli_fakes import AGENT_LAUNCH, FAKE_RUNTIME, FakeRuntimeLauncher
from tests.fake_busybox import LISTENS
from tests.kiro_messages import build_unreadable_failed_call, read_opened_then_unreadable
from tests.spawner_fakes import RecordingSpawner, spawn_running_here
from tests.telemetry_helpers import Traced

FAKE_ACP = Path(__file__).parent / "fake_acp.py"
FAKE_BUSYBOX = Path(__file__).parent / "fake_busybox.py"
KIRO_EXECUTABLE = KIRO_DESCRIPTION.executable


def on(runtime: str, *names: str) -> dict[str, Role]:
    return {
        name: role.model_copy(update={"runtime": runtime}) if name in names else role
        for name, role in ROLES.items()
    }


def disabled(roles: dict[str, Role], *names: str) -> dict[str, Role]:
    return {
        name: role.model_copy(update={"enabled": False}) if name in names else role
        for name, role in roles.items()
    }


GATEWAY_LAUNCH = replace(AGENT_LAUNCH, url="http://orbit-gateway-r1:8080/mcp")


async def start_turn(launcher: AgentLauncher) -> None:
    with pytest.raises(RuntimeError, match=r"^Could not start "):
        [event async for event in launcher.run_agent(GATEWAY_LAUNCH)]


async def test_a_claude_launcher_built_by_its_runner_starts_turns_through_its_spawner() -> None:
    spawner = RecordingSpawner()
    await start_turn(build_launcher(CLAUDE, spawner, NoTelemetry(), AgentCollector()))
    assert [spawn.command[0] for spawn in spawner.spawns] == ["claude"]


async def test_a_kiro_launcher_built_by_its_runner_starts_turns_through_its_spawner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    spawner = RecordingSpawner()
    await start_turn(RUNNERS[KIRO].build(RunnerWiring(spawner, NoTelemetry())))
    assert [spawn.command[0] for spawn in spawner.spawns] == [BUSYBOX]


@pytest.mark.parametrize(("runtime", "executable"), [(CLAUDE, "claude"), (KIRO, BUSYBOX)])
async def test_each_launcher_the_runtimes_build_starts_turns_through_their_spawner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runtime: str, executable: str
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    spawner = RecordingSpawner()
    await start_turn(build_runtimes(on(KIRO, CODER), spawner, NoTelemetry())[runtime])
    assert [spawn.command[0] for spawn in spawner.spawns] == [executable]


def test_a_claude_launcher_built_by_its_runner_sends_telemetry_to_the_collector() -> None:
    launcher = build_launcher(
        CLAUDE, RecordingSpawner(), NoTelemetry(), AgentCollector("http://collector:4317", "grpc")
    )
    assert isinstance(launcher, ClaudeCliRunner)
    env = launcher.env(AGENT_LAUNCH)
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://collector:4317"
    assert env["OTEL_EXPORTER_OTLP_PROTOCOL"] == "grpc"


def test_a_kiro_launcher_built_by_its_runner_sweeps_configs_stale_by_its_clock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    now = datetime(2026, 10, 25, 12, tzinfo=UTC)
    agents = tmp_path / ".kiro" / "agents"
    agents.mkdir(parents=True)
    stale, recent = agents / "orbit-agent-1.json", agents / "orbit-agent-2.json"
    stale.write_text("{}")
    recent.write_text("{}")
    os.utime(stale, ((now - timedelta(days=2)).timestamp(),) * 2)
    os.utime(recent, ((now - timedelta(hours=2)).timestamp(),) * 2)

    launcher = RUNNERS[KIRO].build(
        RunnerWiring(RecordingSpawner(), NoTelemetry(), "http://collector:4317", clock=lambda: now)
    )

    assert isinstance(launcher, KiroAcpRunner)
    assert sorted(agents.iterdir()) == [recent]


def test_kiro_is_built_for_a_role_running_on_it_sweeping_away_leftover_configs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    agents = tmp_path / ".kiro" / "agents"
    agents.mkdir(parents=True)
    leftover, fresh = agents / "orbit-agent-1.json", agents / "orbit-agent-2.json"
    leftover.write_text("{}")
    fresh.write_text("{}")
    stale = (datetime.now(UTC) - timedelta(days=2)).timestamp()
    os.utime(leftover, (stale, stale))

    launchers = build_runtimes(on(KIRO, CODER), RecordingSpawner(), NoTelemetry())
    assert list(launchers) == [CLAUDE, KIRO]
    assert isinstance(launchers[KIRO], KiroAcpRunner)
    assert sorted(agents.iterdir()) == [fresh]


def test_the_runtime_the_enabled_roles_use_is_built_with_no_executable_on_orbits_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    launchers = build_runtimes(ROLES, RecordingSpawner(), NoTelemetry())
    assert list(launchers) == [CLAUDE]
    assert isinstance(launchers[CLAUDE], ClaudeCliRunner)


@pytest.mark.usefixtures("fake_runtime")
def test_each_runtime_some_enabled_role_uses_is_built() -> None:
    launchers = build_runtimes(on(FAKE_RUNTIME, CODER), RecordingSpawner(), NoTelemetry())
    assert list(launchers) == [CLAUDE, FAKE_RUNTIME]
    assert isinstance(launchers[FAKE_RUNTIME], FakeRuntimeLauncher)


@pytest.mark.usefixtures("fake_runtime")
def test_a_runtime_no_enabled_role_uses_isnt_built() -> None:
    roles = disabled(on(FAKE_RUNTIME, *ROLES), PLANNER)
    roles[PLANNER] = roles[PLANNER].model_copy(update={"runtime": CLAUDE})
    assert list(build_runtimes(roles, RecordingSpawner(), NoTelemetry())) == [FAKE_RUNTIME]


@pytest.mark.usefixtures("fake_runtime")
def test_a_registered_runners_class_says_what_its_runtime_is_can_do_and_takes() -> None:
    assert describe_runtimes()[FAKE_RUNTIME] is FakeRuntimeLauncher.description
    assert list_runtime_capabilities()[FAKE_RUNTIME] is FakeRuntimeLauncher.capabilities
    assert list_full_model_ids()[FAKE_RUNTIME] is FakeRuntimeLauncher.full_model_ids


class StandInSpawner:
    """Starts each command here, with the stand-ins for ``kiro-cli`` and busybox in their place,
    the ACP one replaying ``scenario``."""

    def __init__(self, scenario: Path) -> None:
        self.stand_ins = {
            KIRO_EXECUTABLE: (sys.executable, str(FAKE_ACP), str(scenario)),
            BUSYBOX: (sys.executable, str(FAKE_BUSYBOX), LISTENS),
        }

    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[RunningProcess]:
        program, *arguments = command
        return spawn_running_here((*self.stand_ins.get(program, (program,)), *arguments), options)


async def test_the_kiro_runner_the_runtimes_build_records_an_unreadable_message_on_their_telemetry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    scenario = tmp_path / "scenario.json"
    agents_dir = tmp_path / ".kiro" / "agents"
    scenario.write_text(
        json.dumps({"messages": read_opened_then_unreadable(), "agents_dir": str(agents_dir)})
    )
    traced = Traced()
    launcher = build_runtimes(on(KIRO, CODER), StandInSpawner(scenario), traced.telemetry)[KIRO]

    with pytest.raises(RuntimeError, match=r"^Unexpected output from kiro-cli: "):
        [event async for event in launcher.run_agent(GATEWAY_LAUNCH)]

    [record] = traced.records(RecordName.KIRO_UNEXPECTED_OUTPUT)
    assert json.loads(str(record.log_record.body)) == build_unreadable_failed_call()
    assert record.log_record.severity_text == "WARN"
