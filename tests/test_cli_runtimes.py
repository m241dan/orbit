"""The runtimes the CLI knows, and the launchers it builds for those a workspace's enabled roles
run on, once their executables are found on PATH."""

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from orbit.agent.api import (
    RUNNERS,
    AgentLauncher,
    ClaudeCliRunner,
    KiroAcpRunner,
    Role,
    RunnerWiring,
    WorkspaceUnavailable,
)
from orbit.agent.application.ports import ContainerPlace
from orbit.agent.domain.runtimes import CLAUDE, KIRO, MinimumVersion
from orbit.agent.external.runtimes import (
    describe_runtimes,
    list_full_model_ids,
    list_runtime_capabilities,
)
from orbit.cli.runtimes import build_launcher, build_runtimes
from orbit.protocol import (
    BUILT_IN_ROLE_NAMES,
    CODER,
    KNOWLEDGE_REVIEWERS,
    LENS_REVIEWERS,
    PLANNER,
    SUPER_LENS_REVIEWERS,
)
from orbit.telemetry import AgentCollector
from tests.agent_fakes import ROLES
from tests.cli_fakes import AGENT_LAUNCH, FAKE_RUNTIME, FakeRuntimeLauncher
from tests.spawner_fakes import RecordingSpawner
from tests.stand_ins import stand_in

NOT_ON_PATH = (
    f"Roles {', '.join(BUILT_IN_ROLE_NAMES)} use the runtime claude, but claude isn't on PATH."
    " Install Claude Code, or set those roles' runtime to one you have."
)


def on(runtime: str, *names: str) -> dict[str, Role]:
    """The roles of :data:`ROLES`, those named ``names`` running on ``runtime``."""
    return {
        name: role.model_copy(update={"runtime": runtime}) if name in names else role
        for name, role in ROLES.items()
    }


def disabled(roles: dict[str, Role], *names: str) -> dict[str, Role]:
    """``roles``, those named ``names`` disabled."""
    return {
        name: role.model_copy(update={"enabled": False}) if name in names else role
        for name, role in roles.items()
    }


CONTAINED_LAUNCH = replace(AGENT_LAUNCH, place=ContainerPlace("container-1", "/work"))
""":data:`AGENT_LAUNCH`, housed in a container, as orbit starts every turn."""


async def start_turn(launcher: AgentLauncher) -> None:
    """Run one turn of :data:`CONTAINED_LAUNCH`'s agent on ``launcher``, whose spawner starts
    nothing, so the turn fails to start."""
    with pytest.raises(RuntimeError, match=r"^Could not start "):
        [event async for event in launcher.run_agent(CONTAINED_LAUNCH)]


async def test_a_claude_launcher_built_by_its_runner_starts_turns_through_its_spawner() -> None:
    spawner = RecordingSpawner()
    await start_turn(build_launcher(CLAUDE, spawner, AgentCollector()))
    assert [spawn.command[0] for spawn in spawner.spawns] == ["claude"]


async def test_a_kiro_launcher_built_by_its_runner_starts_turns_through_its_spawner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    spawner = RecordingSpawner()
    await start_turn(RUNNERS[KIRO].build(RunnerWiring(spawner)))
    assert [spawn.command[0] for spawn in spawner.spawns] == ["kiro-cli"]


@pytest.mark.parametrize(("runtime", "executable"), [(CLAUDE, "claude"), (KIRO, "kiro-cli")])
async def test_each_launcher_the_runtimes_build_starts_turns_through_their_spawner(
    monkeypatch: pytest.MonkeyPatch,
    stand_in_bin: Path,
    tmp_path: Path,
    runtime: str,
    executable: str,
) -> None:
    put_kiro_on_path(monkeypatch, tmp_path, stand_in_bin, "echo kiro-cli 2.32.0")
    spawner = RecordingSpawner()
    await start_turn(build_runtimes(on(KIRO, CODER), spawner)[runtime])
    assert [spawn.command[0] for spawn in spawner.spawns] == [executable]


def test_claude_is_claude_codes_cli_on_path() -> None:
    claude = RUNNERS[CLAUDE].description
    assert (claude.executable, claude.install) == ("claude", "Install Claude Code")
    assert isinstance(build_launcher(CLAUDE, RecordingSpawner(), AgentCollector()), ClaudeCliRunner)


def test_a_claude_launcher_built_by_its_runner_sends_telemetry_to_the_collector() -> None:
    launcher = build_launcher(
        CLAUDE, RecordingSpawner(), AgentCollector("http://collector:4317", "grpc")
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
        RunnerWiring(RecordingSpawner(), "http://collector:4317", clock=lambda: now)
    )

    assert isinstance(launcher, KiroAcpRunner)
    assert sorted(agents.iterdir()) == [recent]


def test_kiro_is_kiros_cli_on_path() -> None:
    kiro = RUNNERS[KIRO].description
    assert (kiro.executable, kiro.install) == ("kiro-cli", "Install the Kiro CLI and log in")
    assert kiro.minimum == MinimumVersion((2, 32, 0), "--version", "Update the Kiro CLI")


def test_kiro_is_built_once_its_cli_is_found_sweeping_away_leftover_configs(
    monkeypatch: pytest.MonkeyPatch, stand_in_bin: Path, tmp_path: Path
) -> None:
    kiro_bin = tmp_path / "kiro-bin"
    stand_in(kiro_bin, "kiro-cli")
    monkeypatch.setenv("PATH", f"{kiro_bin}{os.pathsep}{stand_in_bin}")
    monkeypatch.setenv("HOME", str(tmp_path))
    agents = tmp_path / ".kiro" / "agents"
    agents.mkdir(parents=True)
    leftover, fresh = agents / "orbit-agent-1.json", agents / "orbit-agent-2.json"
    leftover.write_text("{}")
    fresh.write_text("{}")
    stale = (datetime.now(UTC) - timedelta(days=2)).timestamp()
    os.utime(leftover, (stale, stale))

    launchers = build_runtimes(on(KIRO, CODER), RecordingSpawner())
    assert list(launchers) == [CLAUDE, KIRO]
    assert isinstance(launchers[KIRO], KiroAcpRunner)
    assert sorted(agents.iterdir()) == [fresh]


def test_kiros_missing_cli_names_its_roles_and_how_to_install_it(
    monkeypatch: pytest.MonkeyPatch, stand_in_bin: Path
) -> None:
    monkeypatch.setenv("PATH", str(stand_in_bin))
    with pytest.raises(WorkspaceUnavailable) as raised:
        build_runtimes(on(KIRO, CODER, PLANNER), RecordingSpawner())
    assert str(raised.value) == (
        "Roles planner, coder use the runtime kiro, but kiro-cli isn't on PATH. Install the Kiro"
        " CLI and log in, or set those roles' runtime to one you have."
    )


def put_kiro_on_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stand_in_bin: Path, script: str
) -> Path:
    """Put a ``kiro-cli`` running ``script``, a shell script's body, first on PATH, with HOME in
    ``tmp_path``; returns the log it appends each call's arguments to."""
    kiro_bin = tmp_path / "kiro-bin"
    kiro_bin.mkdir()
    calls = tmp_path / "kiro-calls"
    calls.touch()
    executable = kiro_bin / "kiro-cli"
    executable.write_text(f'#!/bin/sh\necho "$@" >> {calls}\n{script}\n')
    executable.chmod(0o755)
    monkeypatch.setenv("PATH", f"{kiro_bin}{os.pathsep}{stand_in_bin}")
    monkeypatch.setenv("HOME", str(tmp_path))
    return calls


def test_a_kiro_cli_older_than_kiro_accepts_names_its_roles_and_version(
    monkeypatch: pytest.MonkeyPatch, stand_in_bin: Path, tmp_path: Path
) -> None:
    calls = put_kiro_on_path(monkeypatch, tmp_path, stand_in_bin, "echo kiro-cli 2.20.1")
    with pytest.raises(WorkspaceUnavailable) as raised:
        build_runtimes(on(KIRO, CODER), RecordingSpawner())
    assert str(raised.value) == (
        "Roles coder use the runtime kiro, which needs kiro-cli 2.32.0 or later; you have 2.20.1."
        " Update the Kiro CLI, or set those roles' runtime to one you have."
    )
    assert calls.read_text() == "--version\n"


@pytest.mark.parametrize(
    "script",
    [
        "echo kiro-cli 2.32.0",
        "echo kiro-cli 3.1.4",
        "echo something else",
        "echo kiro-cli 2.20.1; exit 1",
    ],
)
def test_a_kiro_cli_recent_enough_or_whose_version_cant_be_told_is_accepted(
    monkeypatch: pytest.MonkeyPatch, stand_in_bin: Path, tmp_path: Path, script: str
) -> None:
    put_kiro_on_path(monkeypatch, tmp_path, stand_in_bin, script)
    assert list(build_runtimes(on(KIRO, CODER), RecordingSpawner())) == [CLAUDE, KIRO]


def test_kiros_version_isnt_asked_when_no_enabled_role_runs_on_it(
    monkeypatch: pytest.MonkeyPatch, stand_in_bin: Path, tmp_path: Path
) -> None:
    calls = put_kiro_on_path(monkeypatch, tmp_path, stand_in_bin, "echo kiro-cli 2.20.1")
    assert list(build_runtimes(disabled(on(KIRO, CODER), CODER), RecordingSpawner())) == [CLAUDE]
    assert calls.read_text() == ""


def test_claudes_version_is_never_checked() -> None:
    assert RUNNERS[CLAUDE].description.minimum is None


def test_the_runtime_the_enabled_roles_use_is_built() -> None:
    launchers = build_runtimes(ROLES, RecordingSpawner())
    assert list(launchers) == [CLAUDE]
    assert isinstance(launchers[CLAUDE], ClaudeCliRunner)


def test_a_runtime_whose_executable_isnt_on_path_names_the_roles_using_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(WorkspaceUnavailable) as raised:
        build_runtimes(ROLES, RecordingSpawner())
    assert str(raised.value) == NOT_ON_PATH


def test_only_the_enabled_roles_using_a_missing_runtime_are_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    roles = disabled(
        ROLES,
        "experimenter",
        "reviewer",
        "configurator",
        *LENS_REVIEWERS,
        *SUPER_LENS_REVIEWERS,
        *KNOWLEDGE_REVIEWERS,
        "overview-writer",
        "habitat-builder",
    )
    with pytest.raises(WorkspaceUnavailable, match=r"^Roles planner, coder use the runtime"):
        build_runtimes(roles, RecordingSpawner())


def test_each_runtime_some_enabled_role_uses_is_built(fake_runtime: Path) -> None:
    launchers = build_runtimes(on(FAKE_RUNTIME, CODER), RecordingSpawner())
    assert list(launchers) == [CLAUDE, FAKE_RUNTIME]
    assert isinstance(launchers[FAKE_RUNTIME], FakeRuntimeLauncher)


def test_a_runtime_no_enabled_role_uses_isnt_looked_for_or_built(
    fake_runtime: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(fake_runtime))
    roles = disabled(on(FAKE_RUNTIME, *ROLES), PLANNER)
    roles[PLANNER] = roles[PLANNER].model_copy(update={"runtime": CLAUDE})
    assert list(build_runtimes(roles, RecordingSpawner())) == [FAKE_RUNTIME]


def test_a_second_runtimes_missing_executable_names_its_roles_and_how_to_install_it(
    fake_runtime: Path, monkeypatch: pytest.MonkeyPatch, stand_in_bin: Path
) -> None:
    monkeypatch.setenv("PATH", str(stand_in_bin))
    with pytest.raises(WorkspaceUnavailable) as raised:
        build_runtimes(on(FAKE_RUNTIME, CODER), RecordingSpawner())
    assert str(raised.value) == (
        "Roles coder use the runtime fake, but fake-agent isn't on PATH. Install the fake, or set"
        " those roles' runtime to one you have."
    )


def test_a_registered_runners_class_says_what_its_runtime_is_can_do_and_takes(
    fake_runtime: Path,
) -> None:
    assert describe_runtimes()[FAKE_RUNTIME] is FakeRuntimeLauncher.description
    assert list_runtime_capabilities()[FAKE_RUNTIME] is FakeRuntimeLauncher.capabilities
    assert list_full_model_ids()[FAKE_RUNTIME] is FakeRuntimeLauncher.full_model_ids
