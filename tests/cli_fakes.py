"""Fakes for the CLI: the WebSocket session it connects and the runtimes it finds."""

import os
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.control_plane import ControlPlane
from orbit.agent.application.ports import AgentLaunch, ContainerPlace, Spawner
from orbit.agent.application.tasks import make_id
from orbit.agent.application.workspace_host import HostParts
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.runtimes import CLAUDE, RUNTIME_NAMES, FullIdRule, RuntimeDescription
from orbit.agent.domain.server import ServerSettings
from orbit.agent.external.claude_cli import ClaudeCliRunner
from orbit.agent.external.runtimes import RUNNERS
from orbit.protocol import PROTOCOL_VERSION, CommandEnvelope, Hello, Settings
from orbit.telemetry import Off, TelemetryRun, TelemetrySettings
from tests.agent_fakes import LIMITED, LIMITED_RUNTIME, host_for
from tests.server_fakes import serving_plane
from tests.stand_ins import stand_in

FAKE_RUNTIME = "fake"
"""A second runtime the tests that ask for it have orbit know, which can do all Claude Code
can."""

FAKE_EXECUTABLE = "fake-agent"
"""The executable :data:`FAKE_RUNTIME`'s and :data:`~tests.agent_fakes.LIMITED_RUNTIME`'s turns
run."""


class FakeRuntimeLauncher(ClaudeCliRunner):
    """:data:`FAKE_RUNTIME`'s launcher: a Claude CLI runner running its executable, which takes
    any model name as a full id, started by ``spawner``, whose agents send their telemetry to the
    OTLP collector at ``endpoint`` over ``protocol``, if given."""

    description = RuntimeDescription(FAKE_RUNTIME, FAKE_EXECUTABLE)
    full_model_ids = FullIdRule(".+", "any name")

    def __init__(
        self,
        *,
        spawner: Spawner,
        endpoint: str | None = None,
        protocol: str = "http/protobuf",
    ) -> None:
        super().__init__((FAKE_EXECUTABLE,), endpoint=endpoint, protocol=protocol, spawner=spawner)


class LimitedLauncher(FakeRuntimeLauncher):
    """:data:`~tests.agent_fakes.LIMITED_RUNTIME`'s launcher, which can do as little as
    :data:`~tests.agent_fakes.LIMITED` says."""

    capabilities = LIMITED
    description = RuntimeDescription(LIMITED_RUNTIME, FAKE_EXECUTABLE)


def know_runtime(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str, launcher: type[FakeRuntimeLauncher]
) -> Path:
    """Have orbit know a second runtime, ``name``, launched by a ``launcher``, which is, can do
    and takes the full model ids its class says, and put a stand-in for its executable on PATH
    in the directory returned. As adding a real runtime does, it names the runtime in the
    domain's ``RUNTIME_NAMES``, for config and role validation, and adds its launcher to
    ``RUNNERS``."""
    directory = tmp_path / "fake-bin"
    stand_in(directory, FAKE_EXECUTABLE)
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr("orbit.agent.domain.runtimes.RUNTIME_NAMES", (*RUNTIME_NAMES, name))
    monkeypatch.setitem(RUNNERS, name, launcher)
    return directory


@pytest.fixture
def fake_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Have orbit know a second runtime, :data:`FAKE_RUNTIME`, launched by a
    :class:`FakeRuntimeLauncher`, and put a stand-in for its executable on PATH in the directory
    returned."""
    return know_runtime(monkeypatch, tmp_path, FAKE_RUNTIME, FakeRuntimeLauncher)


@pytest.fixture
def limited_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Have orbit know a second runtime, :data:`~tests.agent_fakes.LIMITED_RUNTIME`, launched by
    a :class:`LimitedLauncher`, and put a stand-in for its executable on PATH in the directory
    returned."""
    return know_runtime(monkeypatch, tmp_path, LIMITED_RUNTIME, LimitedLauncher)


@dataclass
class FakeClient:
    """The WebSocket session built: where to, shown the token read from which file, verified
    with which context."""

    url: str
    token_file: Path | None
    ssl_context: ssl.SSLContext | None = None


HELLO = CommandEnvelope(
    command_id="hello", payload=Hello(client="tests", protocol_version=PROTOCOL_VERSION)
)


@asynccontextmanager
async def control_plane(settings: ServerSettings) -> AsyncIterator[int]:
    """A control plane serving as ``settings`` say, and its port."""
    served = ControlPlane([host_for()])
    async with serving_plane(served, served.close, settings) as (url, _):
        yield int(url.rstrip("/").rsplit(":", 1)[1])


@dataclass
class StartedTelemetry(Off):
    """Telemetry the CLI started with ``settings`` for orbit running as ``run``, recording
    nothing, and whether it was closed."""

    settings: TelemetrySettings
    run: TelemetryRun
    closed: bool = False

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def started_telemetry(monkeypatch: pytest.MonkeyPatch) -> list[StartedTelemetry]:
    """The telemetry the CLI starts, each a :class:`StartedTelemetry`."""
    started: list[StartedTelemetry] = []

    def start(settings: TelemetrySettings, run: TelemetryRun) -> StartedTelemetry:
        started.append(StartedTelemetry(settings, run))
        return started[-1]

    monkeypatch.setattr("orbit.cli.telemetry.start_telemetry", start)
    return started


AGENT_LAUNCH = AgentLaunch(
    Agent("agent-1", "coder", "t1", "token-1"),
    "url",
    "Go.",
    Settings(),
    ".",
    "",
    (),
    "w",
    process_tag=make_id(),
    place=ContainerPlace("container-1", "/work"),
)
"""A launch, housed in a container, as orbit starts every turn, whose environment shows what the
agents a runner the CLI built runs are given."""


@pytest.fixture
def runners(monkeypatch: pytest.MonkeyPatch) -> list[ClaudeCliRunner]:
    """The runners of agents the CLI builds, one for each workspace."""
    built: list[ClaudeCliRunner] = []

    class RecordedRunner(ClaudeCliRunner):
        """A Claude CLI runner that records itself among those built."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            built.append(self)

    monkeypatch.setitem(RUNNERS, CLAUDE, RecordedRunner)
    return built


@pytest.fixture
def host_parts(monkeypatch: pytest.MonkeyPatch) -> list[HostParts]:
    """The parts of each workspace host the CLI builds."""
    built: list[HostParts] = []

    def make(*args: Any, **kwargs: Any) -> HostParts:
        built.append(HostParts(*args, **kwargs))
        return built[-1]

    monkeypatch.setattr("orbit.cli.backend.HostParts", make)
    return built
