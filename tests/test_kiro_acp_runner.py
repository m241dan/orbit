import asyncio
import gc
import json
import logging
import os
import re
import sys
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import (
    AgentLaunch,
    ContainerPlace,
    KilledForMemory,
    ResumeFailed,
    RunningProcess,
    Spawner,
    SpawnOptions,
)
from orbit.agent.application.tasks import make_id
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.cgroup_memory import ProcessEnding
from orbit.agent.domain.kiro_forwarder import (
    BUSYBOX,
    PROBE_INTERVAL,
    build_forwarder_command,
    build_forwarder_probe,
    build_reporting_command,
)
from orbit.agent.domain.mounts import AGENT_HOME
from orbit.agent.domain.runner_networks import KIRO_MCP_PORT
from orbit.agent.domain.runner_rules import STAT_START_INDEX
from orbit.agent.domain.runtimes import KIRO, Failure
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external import claude_cli, kiro_acp_runner, kiro_forwarding
from orbit.agent.external.cli_turns import Crashed
from orbit.agent.external.container_spawner import ContainerSpawner
from orbit.agent.external.kiro_acp_runner import (
    ACP_ARGS,
    AGENT_RULES,
    CAPABILITIES,
    KiroAcpRunner,
    build_kiro_env,
    read_tool_title,
)
from orbit.agent.external.kiro_agents import (
    KiroAgentFiles,
    build_kiro_acp_agent_config,
    build_kiro_home_files,
    name_contained_config,
)
from orbit.agent.external.kiro_forwarding import ForwarderFailed, KiroForwarding
from orbit.protocol import (
    AUTO_PLANNER_FAILED,
    PLANNER,
    AssistantMessage,
    AutoEnded,
    ErrorOccurred,
    Event,
    SetPlannerDepth,
    Settings,
    ToolCallFinished,
    ToolCallStarted,
    TurnFinished,
    TurnStarted,
    Usage,
)
from orbit.tracing import (
    AttributeKey,
    Attributes,
    AttributeValue,
    NoSpan,
    NoTelemetry,
    RecordName,
    Telemetry,
    use_span,
)
from tests.agent_fakes import ROLES, plan, read_notices, send, session_for
from tests.fake_acp import read_calls
from tests.fake_busybox import EXITS, GARBLED, LISTENS, REFUSES, UNREPORTED
from tests.kiro_messages import (
    PLANTED,
    UNREADABLE_SHAPE,
    build_unreadable_failed_call,
    read_opened_then_unreadable,
)
from tests.process_checks import wait_until_gone
from tests.runtime_fakes import FakeHabitatRuntime
from tests.spawner_fakes import (
    HereSpawner,
    MovedSpawner,
    RecordingSpawner,
    Spawn,
    TrackingSpawner,
)
from tests.telemetry_helpers import GivenRecord, RecordingRecords
from tests.waiting import eventually, eventually_sync

FAKE_ACP = Path(__file__).parent / "fake_acp.py"
FAKE_BUSYBOX = Path(__file__).parent / "fake_busybox.py"
FIXTURES = Path(__file__).parent / "fixtures" / "kiro" / "acp"
SESSION_ID = "sess_00000000-0000-0000-0000-000000000001"
URL = "http://orbit-gateway-r1:8080/mcp"
TOOLS = ("get_task", "complete_task", "report_progress")
CODER = Agent(id="agent-3", role="coder", task_id="7", token="s3cret")
RESUMED = Agent(id="agent-3", role="coder", task_id="7", token="n3w")
PLAIN_CREDITS = 0.01139611791044776
PLAIN_DURATION_MS = 1140
KIRO_URL = f"http://127.0.0.1:{KIRO_MCP_PORT}/mcp"
UNREACHABLE = f"orbit's MCP server at {re.escape(KIRO_URL)}$"
FETCH_FAILED = f"orbit's MCP server at {re.escape(KIRO_URL)}: fetch failed$"
EFFORT_NOTE = "kiro's model auto ignores effort; coder runs without it."


def forwarding_as(mode: str) -> KiroForwarding:
    return KiroForwarding((sys.executable, str(FAKE_BUSYBOX), mode), KIRO_MCP_PORT)


LISTENING = forwarding_as(LISTENS)


def make_runner(tmp_path: Path, **scenario: Any) -> tuple[KiroAcpRunner, Path]:
    return make_runner_spawning(tmp_path, HereSpawner(), **scenario)


def make_runner_spawning(
    tmp_path: Path, spawner: Spawner, **scenario: Any
) -> tuple[KiroAcpRunner, Path]:
    return make_runner_recording(tmp_path, spawner, NoTelemetry(), **scenario)


def make_runner_recording(
    tmp_path: Path, spawner: Spawner, telemetry: Telemetry, **scenario: Any
) -> tuple[KiroAcpRunner, Path]:
    agents_dir = tmp_path / "agents"
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps({**scenario, "agents_dir": str(agents_dir)}))
    command = (sys.executable, str(FAKE_ACP), str(scenario_path))
    return KiroAcpRunner(
        command=command,
        telemetry=telemetry,
        files=KiroAgentFiles(agents_dir),
        spawner=spawner,
        forwarding=LISTENING,
    ), scenario_path


def launch_of(
    agent: Agent, settings: Settings | None = None, cwd: str = ".", session_id: str = "session-1"
) -> AgentLaunch:
    return AgentLaunch(
        agent,
        URL,
        f"You are {agent.id}.",
        settings or Settings(),
        cwd,
        "Do the work.",
        TOOLS,
        "workspace-1",
        session_id=session_id,
        process_tag=make_id(),
        place=ContainerPlace("c1", cwd),
    )


async def run_agent(runner: KiroAcpRunner, launch: AgentLaunch) -> list[Event]:
    return [event async for event in runner.run_agent(launch)]


async def converse(runner: KiroAcpRunner, launch: AgentLaunch, turn_id: str = "t") -> list[Event]:
    return [event async for event in runner.converse(turn_id, launch)]


def recorded(name: str) -> list[dict[str, Any]]:
    text = (FIXTURES / name).read_text()
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def index_of(lines: list[dict[str, Any]], method: str) -> int:
    return next(i for i, line in enumerate(lines) if line["message"].get("method") == method)


def index_of_response(lines: list[dict[str, Any]], request_id: int) -> int:
    return next(
        i
        for i, line in enumerate(lines)
        if line["direction"] == "out" and line["message"].get("id") == request_id
    )


def index_of_text(lines: list[dict[str, Any]], text: str) -> int:
    return next(i for i, line in enumerate(lines) if text in json.dumps(line))


def received_methods(scenario: Path) -> list[str]:
    [call] = read_calls(scenario)
    return [message.get("method", "reply") for message in call["received"]]


def session_new(scenario: Path) -> dict[str, Any]:
    [call] = read_calls(scenario)
    [params] = [m["params"] for m in call["received"] if m.get("method") == "session/new"]
    found: dict[str, Any] = params
    return found


def calls_started(events: list[Event]) -> list[ToolCallStarted]:
    return [event for event in events if isinstance(event, ToolCallStarted)]


def calls_finished(events: list[Event]) -> set[str]:
    return {event.call_id for event in events if isinstance(event, ToolCallFinished)}


def configs(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "agents").glob("orbit-*"))


def record_loop_errors() -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    asyncio.get_running_loop().set_exception_handler(lambda _, context: errors.append(context))
    return errors


def has_received(scenario: Path, method: str) -> bool:
    return any(
        message.get("method") == method
        for call in read_calls(scenario)
        for message in call["received"]
    )


async def run_until_received(
    turn: AsyncIterator[Event], scenario: Path, method: str
) -> asyncio.Task[None]:

    async def consume() -> None:
        async for _ in turn:
            pass

    task = asyncio.create_task(consume())
    await eventually(lambda: has_received(scenario, method))
    return task


async def cancel_once_received(turn: AsyncIterator[Event], scenario: Path, method: str) -> None:
    """Run ``turn`` as a task and cancel it once the stand-in has received ``method``; raises
    the cancellation once the task has ended."""
    task = await run_until_received(turn, scenario, method)
    task.cancel()
    await task


class RecordingSpan:
    def __init__(self) -> None:
        self.attributes: dict[str, AttributeValue] = {}

    def set(self, **attributes: AttributeValue) -> None:
        self.attributes.update(attributes)

    def set_attributes(self, attributes: Attributes) -> None:
        self.attributes.update(attributes)

    def event(self, name: str, attributes: Attributes | None = None) -> None: ...

    def error(self, message: str, exception: BaseException | None = None) -> None: ...


async def test_a_plain_turn_replies_and_completes_with_kiros_credits(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, transcript="plain.jsonl")
    events = await run_agent(runner, launch_of(CODER, cwd=str(tmp_path)))

    usage = Usage(credits=PLAIN_CREDITS, duration_ms=PLAIN_DURATION_MS)
    assert events == [
        TurnStarted(turn_id="agent-3", agent_id="agent-3"),
        AssistantMessage(turn_id="agent-3", agent_id="agent-3", text="Ok"),
        TurnFinished(turn_id="agent-3", agent_id="agent-3", reason="completed", usage=usage),
    ]


class Clock:
    """Stands in for the runner module's ``time``, its ``monotonic`` giving ``instants`` in turn."""

    def __init__(self, *instants: float) -> None:
        self.instants = iter(instants)

    def monotonic(self) -> float:
        return next(self.instants)


def without_elapsed_time(line: dict[str, Any]) -> dict[str, Any]:
    text = json.dumps(line).replace('"elapsedTime": 1140, ', "")
    edited: dict[str, Any] = json.loads(text)
    return edited


async def test_a_completion_without_kiros_elapsed_time_takes_the_prompts_own_time(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    lines = [without_elapsed_time(line) for line in recorded("plain.jsonl")]
    assert "elapsedTime" not in json.dumps(lines)
    monkeypatch.setattr(kiro_acp_runner, "time", Clock(100.0, 102.5))
    runner, _ = make_runner(tmp_path, messages=lines)
    events = await run_agent(runner, launch_of(CODER, cwd=str(tmp_path)))

    finished = events[-1]
    assert isinstance(finished, TurnFinished) and finished.reason == "completed"
    assert finished.usage == Usage(credits=PLAIN_CREDITS, duration_ms=2500)


async def test_kiro_runs_on_v3_in_a_session_of_the_agents_own_config(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, transcript="plain.jsonl")
    launch = launch_of(CODER, cwd=str(tmp_path))
    await run_agent(runner, launch)

    [call] = read_calls(scenario)
    assert call["argv"] == ["acp", "--agent-engine", "v3"]
    assert call["cwd"] == str(tmp_path)
    assert received_methods(scenario) == ["initialize", "session/new", "session/prompt"]
    initialize = call["received"][0]["params"]
    assert initialize == {
        "protocolVersion": 1,
        "clientCapabilities": {
            "fs": {"readTextFile": False, "writeTextFile": False},
            "terminal": False,
        },
    }
    params = session_new(scenario)
    name = params["_meta"]["kiro"]["modeId"]
    assert params == {"cwd": str(tmp_path), "mcpServers": [], "_meta": {"kiro": {"modeId": name}}}
    assert name == name_contained_config(CODER.id)
    prompt = call["received"][2]["params"]
    assert prompt == {"sessionId": SESSION_ID, "prompt": [{"type": "text", "text": launch.prompt}]}


async def test_kiro_carries_its_launchs_process_tag(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, transcript="plain.jsonl")
    await run_agent(runner, replace(launch_of(CODER), process_tag="tag-9"))

    [call] = read_calls(scenario)
    assert call["tags"][-1] == "tag-9"


async def test_orbits_tool_calls_come_through_as_starts_and_finishes(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, transcript="orbit-tools.jsonl")
    events = await run_agent(runner, launch_of(CODER))

    started = calls_started(events)
    assert [event.name for event in started] == [
        "@orbit/get_task",
        "@orbit/report_progress",
        "@orbit/complete_task",
    ]
    assert {event.call_id for event in started} <= calls_finished(events)
    assert {event.model_dump()["agent_id"] for event in events} == {"agent-3"}


async def test_a_missing_kiro_cli_fails_the_turn_with_kiros_tools_image_hint(
    tmp_path: Path,
) -> None:
    missing = str(tmp_path / "no-such-kiro")
    files = KiroAgentFiles(tmp_path / "agents")
    runner = KiroAcpRunner(
        telemetry=NoTelemetry(),
        command=(missing,),
        files=files,
        spawner=HereSpawner(),
        forwarding=LISTENING,
    )
    with pytest.raises(RuntimeError) as raised:
        await run_agent(runner, launch_of(CODER))
    assert str(raised.value) == (
        f"Could not start {missing!r}: no such program. "
        "Is the Kiro CLI (kiro-cli) in the habitat's tools image ([habitats] tools_image)?"
    )


def kiro_spawns(spawner: TrackingSpawner) -> list[Spawn]:
    return [spawn for spawn in spawner.spawns if spawn.command[-len(ACP_ARGS) :] == ACP_ARGS]


def tracked_runner(
    tmp_path: Path, forwarding: KiroForwarding, **scenario: Any
) -> tuple[KiroAcpRunner, TrackingSpawner, Path]:
    _, scenario_path = make_runner(tmp_path, **scenario)
    command = (sys.executable, str(FAKE_ACP), str(scenario_path))
    spawner = TrackingSpawner()
    files = KiroAgentFiles(tmp_path / "agents")
    runner = KiroAcpRunner(
        telemetry=NoTelemetry(),
        command=command,
        files=files,
        spawner=spawner,
        forwarding=forwarding,
    )
    return runner, spawner, scenario_path


TCPSVD = build_forwarder_command(LISTENING.busybox, URL, KIRO_MCP_PORT)

FORWARDER = build_reporting_command(LISTENING.busybox, TCPSVD)


async def test_the_forwarder_starts_and_accepts_before_kiro_and_stops_after_it(
    tmp_path: Path,
) -> None:
    runner, spawner, _ = tracked_runner(tmp_path, LISTENING, transcript="plain.jsonl")
    events = await run_agent(runner, launch_of(CODER))

    assert isinstance(events[-1], TurnFinished) and events[-1].reason == "completed"
    forwarder, probe, kiro = spawner.spawns
    assert (
        *LISTENING.busybox,
        "tcpsvd",
        "-c",
        "64",
        "127.0.0.1",
        str(KIRO_MCP_PORT),
        *LISTENING.busybox,
        "nc",
        "orbit-gateway-r1",
        "8080",
    ) == TCPSVD
    assert forwarder.command == FORWARDER
    assert probe.command == build_forwarder_probe(LISTENING.busybox, KIRO_MCP_PORT)
    assert kiro.command[-len(ACP_ARGS) :] == ACP_ARGS
    assert forwarder.place == kiro.place
    assert spawner.stopped == [probe.command, kiro.command, FORWARDER]


async def test_a_cancelled_turn_stops_its_forwarder(tmp_path: Path) -> None:
    runner, spawner, scenario = tracked_runner(tmp_path, LISTENING, transcript="cancel.jsonl")
    with pytest.raises(asyncio.CancelledError):
        await cancel_once_received(runner.run_agent(launch_of(CODER)), scenario, "session/prompt")

    assert spawner.stopped[-1] == FORWARDER


async def test_a_failed_turn_stops_its_forwarder(tmp_path: Path) -> None:
    runner, spawner, _ = tracked_runner(tmp_path, LISTENING, transcript="mcp-unreachable.jsonl")
    with pytest.raises(RuntimeError, match=FETCH_FAILED):
        await run_agent(runner, launch_of(CODER))

    assert spawner.stopped[-1] == FORWARDER


class Naps:
    """Stands in for the forwarder's sleep port, noting each nap and returning at once."""

    def __init__(self) -> None:
        self.taken: list[timedelta] = []

    async def sleep_for(self, duration: timedelta) -> None:
        self.taken.append(duration)


async def test_a_forwarder_that_never_accepts_fails_the_turn_and_starts_no_kiro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    naps = Naps()
    monkeypatch.setattr(kiro_forwarding, "sleep_for", naps.sleep_for)
    monkeypatch.setattr(kiro_forwarding, "PROBE_ATTEMPTS", 3)
    refusing = forwarding_as(REFUSES)
    runner, spawner, scenario = tracked_runner(tmp_path, refusing, transcript="plain.jsonl")
    with pytest.raises(ForwarderFailed) as raised:
        await run_agent(runner, launch_of(CODER))

    assert str(raised.value) == (
        f"The forwarder giving Kiro orbit's tools at {KIRO_URL} accepted no connection within"
        " 0.3 seconds"
    )
    assert naps.taken == [PROBE_INTERVAL] * 3
    assert read_calls(scenario) == []
    assert kiro_spawns(spawner) == []
    tcpsvd = build_forwarder_command(refusing.busybox, URL, KIRO_MCP_PORT)
    assert spawner.stopped[-1] == build_reporting_command(refusing.busybox, tcpsvd)


async def test_a_forwarder_that_exits_fails_the_turn_with_its_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_forwarding, "PROBE_INTERVAL", timedelta(seconds=0.05))
    runner, _, scenario = tracked_runner(tmp_path, forwarding_as(EXITS), transcript="plain.jsonl")
    with pytest.raises(ForwarderFailed) as raised:
        await run_agent(runner, launch_of(CODER))

    assert str(raised.value) == (
        f"The forwarder giving Kiro orbit's tools at {KIRO_URL} exited before it accepted a"
        " connection: tcpsvd: bind: Address in use"
    )
    assert read_calls(scenario) == []


class OwnProcesses:
    """Notes each process a turn says it started, with its command line, once its exec has set
    one, and start ticks as ``/proc`` shows them while it lives."""

    def __init__(self) -> None:
        self.noted: list[ProcessIdentity] = []
        self.seen: list[tuple[str, int]] = []

    def note(self, process: ProcessIdentity) -> None:
        self.noted.append(process)
        proc = Path("/proc") / str(process.pid)
        eventually_sync(lambda: (proc / "cmdline").read_bytes())
        command_line = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode()
        stat = (proc / "stat").read_text().rpartition(")")[2].split()
        self.seen.append((command_line, int(stat[STAT_START_INDEX])))


async def run_noting(
    tmp_path: Path, forwarding: KiroForwarding
) -> tuple[list[Event], OwnProcesses, TrackingSpawner]:
    runner, spawner, _ = tracked_runner(tmp_path, forwarding, transcript="plain.jsonl")
    own = OwnProcesses()
    events = await run_agent(runner, replace(launch_of(CODER), note_own_process=own.note))
    return events, own, spawner


async def test_a_turn_notes_its_forwarders_own_process_before_starting_kiro(
    tmp_path: Path,
) -> None:
    events, own, spawner = await run_noting(tmp_path, LISTENING)

    assert isinstance(events[-1], TurnFinished) and events[-1].reason == "completed"
    [forwarder] = own.noted
    [(command_line, start_ticks)] = own.seen
    assert " tcpsvd " in command_line
    assert start_ticks == forwarder.start_ticks
    assert len(spawner.spawns) == 3


@pytest.mark.parametrize("mode", [UNREPORTED, GARBLED])
async def test_a_forwarder_whose_report_of_itself_never_comes_or_is_garbled_notes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setattr(kiro_forwarding, "REPORT_WAIT", timedelta(seconds=0.05))
    events, own, _ = await run_noting(tmp_path, forwarding_as(mode))

    assert isinstance(events[-1], TurnFinished) and events[-1].reason == "completed"
    assert own.noted == []


async def test_a_forwarder_report_longer_than_a_line_may_be_or_with_no_stdout_names_none() -> None:
    overlong = asyncio.StreamReader(limit=16)
    overlong.feed_data(b"7" * 64 + b"\n")
    overlong.feed_eof()

    assert await kiro_forwarding._read_report(overlong) is None
    assert await kiro_forwarding._read_report(None) is None


async def test_a_turn_cancelled_waiting_for_its_forwarders_report_notes_nothing_and_stops_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_forwarding, "REPORT_WAIT", timedelta(minutes=5))
    unreported = forwarding_as(UNREPORTED)
    runner, spawner, scenario = tracked_runner(tmp_path, unreported, transcript="plain.jsonl")
    own = OwnProcesses()
    launch = replace(launch_of(CODER), note_own_process=own.note)
    turn = asyncio.create_task(run_agent(runner, launch))
    probe = build_forwarder_probe(unreported.busybox, KIRO_MCP_PORT)
    await eventually(lambda: probe in spawner.stopped)
    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await turn

    tcpsvd = build_forwarder_command(unreported.busybox, URL, KIRO_MCP_PORT)
    assert spawner.stopped[-1] == build_reporting_command(unreported.busybox, tcpsvd)
    assert own.noted == []
    assert read_calls(scenario) == []


async def test_a_runner_forwards_with_the_tools_images_busybox_to_the_kiro_port(
    tmp_path: Path,
) -> None:
    spawner = RecordingSpawner()
    runner = KiroAcpRunner(
        telemetry=NoTelemetry(), files=KiroAgentFiles(tmp_path / "agents"), spawner=spawner
    )
    with pytest.raises(ForwarderFailed, match=r"^Could not start '/opt/orbit-tools/bin/busybox'"):
        await run_agent(runner, launch_of(CODER))

    [spawn] = spawner.spawns
    tcpsvd = build_forwarder_command((BUSYBOX,), URL, KIRO_MCP_PORT)
    assert spawn.command == build_reporting_command((BUSYBOX,), tcpsvd)


async def test_a_missing_busybox_fails_the_turn_naming_the_tools_image(tmp_path: Path) -> None:
    missing = str(tmp_path / "no-busybox")
    forwarding = KiroForwarding((missing,), KIRO_MCP_PORT)
    runner, spawner, _ = tracked_runner(tmp_path, forwarding, transcript="plain.jsonl")
    with pytest.raises(ForwarderFailed) as raised:
        await run_agent(runner, launch_of(CODER))

    assert str(raised.value) == (
        f"Could not start {missing!r}: no such program. Is busybox in the habitat's tools image"
        " ([habitats] tools_image)?"
    )
    assert kiro_spawns(spawner) == []


class ProbeRefusingSpawner(TrackingSpawner):
    """A :class:`TrackingSpawner` that can't start the forwarder's probe."""

    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[RunningProcess]:
        if "-z" in command:
            raise OSError("the probe can't start")
        return super().spawn(command, place, options)


async def test_a_probe_that_cant_start_fails_the_turn(tmp_path: Path) -> None:
    files = KiroAgentFiles(tmp_path / "agents")
    spawner = ProbeRefusingSpawner()
    runner = KiroAcpRunner(
        telemetry=NoTelemetry(), files=files, spawner=spawner, forwarding=LISTENING
    )
    with pytest.raises(ForwarderFailed, match=r"^Could not start .*: the probe can't start\.$"):
        await run_agent(runner, launch_of(CODER))


def test_kiros_config_names_the_forwarder_while_claudes_names_the_gateway(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path)
    launch = launch_of(CODER)
    name = name_contained_config(CODER.id)
    config = json.loads(runner.build_home_files(launch)[f".kiro/agents/{name}.json"])

    assert config["mcpServers"]["orbit"]["url"] == KIRO_URL
    assert KiroAcpRunner(telemetry=NoTelemetry(), spawner=RecordingSpawner()).build_home_files(
        launch
    ) == (runner.build_home_files(launch))
    argv = claude_cli.agent_args(launch)
    claude = json.loads(argv[argv.index("--mcp-config") + 1])
    assert claude["mcpServers"]["orbit"]["url"] == URL


async def test_a_turn_hands_the_spawner_its_command_place_cwd_env_and_tag(tmp_path: Path) -> None:
    spawner = TrackingSpawner()
    files = KiroAgentFiles(tmp_path / "agents")
    runner = KiroAcpRunner(
        telemetry=NoTelemetry(),
        command=("kiro-x",),
        files=files,
        spawner=spawner,
        forwarding=LISTENING,
    )
    launch = launch_of(CODER, cwd=str(tmp_path))
    with pytest.raises(RuntimeError, match=r"^Could not start 'kiro-x'"):
        await converse(runner, launch)
    [spawn] = kiro_spawns(spawner)
    assert spawn.command == ("kiro-x", *ACP_ARGS)
    assert spawn.place == ContainerPlace("c1", str(tmp_path))
    options = spawn.options
    assert (options.cwd, options.process_tag, options.memory_watch) == (
        str(tmp_path),
        launch.process_tag,
        "watched",
    )
    assert options.env == build_kiro_env()


async def test_a_launch_in_a_container_hands_the_spawner_that_place(tmp_path: Path) -> None:
    spawner = TrackingSpawner()
    files = KiroAgentFiles(tmp_path / "agents")
    runner = KiroAcpRunner(
        telemetry=NoTelemetry(),
        command=("kiro-x",),
        files=files,
        spawner=spawner,
        forwarding=LISTENING,
    )
    place = ContainerPlace("c1", "/work/repo")
    with pytest.raises(RuntimeError):
        await converse(runner, replace(launch_of(CODER), place=place))
    assert {spawn.place for spawn in spawner.spawns} == {place}


def contained_runner(
    tmp_path: Path,
    ending: ProcessEnding = "exited",
    runtime: FakeHabitatRuntime | None = None,
    **scenario: Any,
) -> tuple[KiroAcpRunner, Path]:
    _, scenario_path = make_runner(tmp_path, transcript="plain.jsonl", **scenario)
    command = (sys.executable, str(FAKE_ACP), str(scenario_path))
    spawner = ContainerSpawner(runtime or FakeHabitatRuntime(ending=ending))
    files = KiroAgentFiles(tmp_path / "agents")
    runner = KiroAcpRunner(
        telemetry=NoTelemetry(), command=command, files=files, spawner=spawner, forwarding=LISTENING
    )
    return runner, scenario_path


@pytest.mark.parametrize(
    ("ending", "raised", "message"),
    [
        ("killed_for_memory", KilledForMemory, "kiro-cli was killed for memory"),
        ("exited", Crashed, "kiro-cli exited with status 137"),
    ],
)
async def test_kiro_killed_for_memory_raises_killed_for_memory_and_a_plain_137_crashes(
    tmp_path: Path, ending: ProcessEnding, raised: type[Exception], message: str
) -> None:
    exit_at = index_of(recorded("plain.jsonl"), "session/prompt") + 1
    runner, _ = contained_runner(tmp_path, ending, exit_at=exit_at, exit=137)
    launch = replace(launch_of(CODER), place=ContainerPlace("c1", "/work/repo"))

    with pytest.raises(raised) as turn_raised:
        await converse(runner, launch)
    with pytest.raises(raised) as agent_raised:
        await run_agent(runner, launch)

    assert (str(agent_raised.value), str(turn_raised.value)) == (message, message)


async def test_kiro_killed_for_memory_is_resumed_from_the_session_it_opened(
    tmp_path: Path,
) -> None:
    exit_at = index_of(recorded("plain.jsonl"), "session/prompt") + 1
    runner, scenario = contained_runner(tmp_path, "killed_for_memory", exit_at=exit_at, exit=137)
    launch = replace(launch_of(CODER), place=ContainerPlace("c1", "/work/repo"))
    with pytest.raises(KilledForMemory):
        await run_agent(runner, launch)

    with pytest.raises(KilledForMemory):
        [event async for event in runner.resume_agent(replace(launch, agent=RESUMED))]

    _, resumed = read_calls(scenario)
    [load] = [m["params"] for m in resumed["received"] if m.get("method") == "session/load"]
    assert load["sessionId"] == SESSION_ID


async def test_a_turn_resumed_after_a_memory_kill_starts_its_own_forwarder(
    tmp_path: Path,
) -> None:
    exit_at = index_of(recorded("plain.jsonl"), "session/prompt") + 1
    runtime = FakeHabitatRuntime(ending="killed_for_memory")
    runner, _ = contained_runner(tmp_path, runtime=runtime, exit_at=exit_at, exit=137)
    first = replace(launch_of(CODER), place=ContainerPlace("c1", "/work/repo"))
    with pytest.raises(KilledForMemory):
        await run_agent(runner, first)
    second = replace(first, agent=RESUMED, place=ContainerPlace("c2", "/work/repo"))
    with pytest.raises(KilledForMemory):
        [event async for event in runner.resume_agent(second)]

    forwarders = [each.container_id for each in runtime.spawned if each.command == FORWARDER]
    assert forwarders == ["c1", "c2"]


async def test_kiro_in_a_container_runs_as_the_config_its_home_files_hold(tmp_path: Path) -> None:
    runner, scenario = contained_runner(tmp_path)
    launch = replace(launch_of(CODER), place=ContainerPlace("c1", "/work/repo"))
    await run_agent(runner, launch)

    [call] = read_calls(scenario)
    name = name_contained_config(CODER.id)
    assert session_new(scenario)["_meta"]["kiro"]["modeId"] == name
    assert call["configs"] == {}
    config = build_kiro_acp_agent_config(AGENT_RULES, launch, KIRO_URL)
    assert runner.build_home_files(launch) == build_kiro_home_files(name, config)


async def test_kiro_in_a_container_opens_its_session_in_the_containers_directory(
    tmp_path: Path,
) -> None:
    runner, scenario = contained_runner(tmp_path)
    await run_agent(runner, replace(launch_of(CODER), place=ContainerPlace("c1", "/work/repo")))

    assert session_new(scenario)["cwd"] == "/work/repo"


async def test_kiro_in_a_container_has_none_of_orbits_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("ORBIT_SECRET_TEST", "leaked")
    runner, scenario = contained_runner(tmp_path)
    await run_agent(runner, replace(launch_of(CODER), place=ContainerPlace("c1", "/work/repo")))

    [call] = read_calls(scenario)
    assert call["env"] == {}
    assert build_kiro_env() == {"HOME": AGENT_HOME}


async def test_an_mcp_server_connected_before_the_session_opens_needs_no_wait(
    tmp_path: Path,
) -> None:
    lines = recorded("plain.jsonl")
    connected = index_of_text(lines, '"connected"')
    opened = index_of_response(lines, 2)
    early = [*lines[:opened], lines[connected], *lines[opened:connected], *lines[connected + 1 :]]
    runner, _ = make_runner(tmp_path, messages=early)
    events = await run_agent(runner, launch_of(CODER))

    assert isinstance(events[-1], TurnFinished) and events[-1].reason == "completed"


async def test_an_unreachable_mcp_server_fails_the_turn_without_a_prompt(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, transcript="mcp-unreachable.jsonl")
    with pytest.raises(RuntimeError, match=FETCH_FAILED):
        await run_agent(runner, launch_of(CODER))

    assert "session/prompt" not in received_methods(scenario)
    assert configs(tmp_path) == []


def orbit_failed_with(error_message: str) -> dict[str, Any]:
    failed = next(
        line
        for line in recorded("mcp-unreachable.jsonl")
        if line["message"].get("method") == "_kiro/mcp/status" and '"failed"' in json.dumps(line)
    )
    [server] = failed["message"]["params"]["servers"]
    reported = {**server, "errorMessage": error_message}
    params = {**failed["message"]["params"], "servers": [reported]}
    return {**failed, "message": {**failed["message"], "params": params}}


async def test_an_mcp_error_naming_the_agents_token_fails_the_turn_without_it(
    tmp_path: Path,
) -> None:
    token = "tok-0123456789abcdef"
    lines = recorded("plain.jsonl")
    opened = index_of_response(lines, 2) + 1
    failure = orbit_failed_with(f"refused {token}\nwith Bearer xyz")
    runner, _ = make_runner(tmp_path, messages=[*lines[:opened], failure])
    agent = Agent(id="agent-3", role="coder", task_id="7", token=token)
    with pytest.raises(RuntimeError) as raised:
        await run_agent(runner, launch_of(agent))

    assert str(raised.value).endswith(
        ": refused [redacted:agent-token] with Bearer [redacted:bearer-token]"
    )


async def test_an_mcp_failure_without_a_reason_fails_the_turn_naming_only_the_url(
    tmp_path: Path,
) -> None:
    lines = recorded("plain.jsonl")
    opened = index_of_response(lines, 2) + 1
    runner, _ = make_runner(tmp_path, messages=[*lines[:opened], orbit_failed_with("")])
    with pytest.raises(RuntimeError, match=UNREACHABLE):
        await run_agent(runner, launch_of(CODER))


async def test_an_mcp_server_never_reported_connected_fails_the_turn_after_the_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_acp_runner, "MCP_WAIT", timedelta(seconds=0.2))
    lines = [
        line
        for line in recorded("plain.jsonl")
        if not (line["message"].get("method") == "_kiro/mcp/status" and "connected" in str(line))
    ]
    runner, scenario = make_runner(tmp_path, messages=lines)
    with pytest.raises(RuntimeError, match=UNREACHABLE):
        await run_agent(runner, launch_of(CODER))

    assert "session/prompt" not in received_methods(scenario)


async def test_kiro_exiting_before_the_mcp_server_connects_fails_the_turn(tmp_path: Path) -> None:
    lines = recorded("plain.jsonl")
    after_result = index_of_response(lines, 2)
    runner, _ = make_runner(tmp_path, transcript="plain.jsonl", exit_at=after_result + 1)
    with pytest.raises(RuntimeError, match=UNREACHABLE):
        await run_agent(runner, launch_of(CODER))


async def test_an_outage_ends_the_turn_in_error_naming_its_type(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, transcript="outage.jsonl")
    events = await run_agent(runner, launch_of(CODER))

    [error] = [event for event in events if isinstance(event, ErrorOccurred)]
    assert error.message.endswith("SERVER_ERROR)")
    assert error.agent_id == "agent-3"
    assert isinstance(events[-1], TurnFinished) and events[-1].reason == "error"


async def test_a_model_kiro_doesnt_know_ends_the_turn_in_error_naming_it(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, transcript="bad-model.jsonl")
    events = await run_agent(runner, launch_of(CODER))

    [error] = [event for event in events if isinstance(event, ErrorOccurred)]
    assert "no-such-model" in error.message


async def test_a_failed_prompt_leaves_asyncio_no_unretrieved_error_to_log(tmp_path: Path) -> None:
    errors = record_loop_errors()
    runner, _ = make_runner(tmp_path, transcript="outage.jsonl")
    events = await run_agent(runner, launch_of(CODER))
    gc.collect()

    assert isinstance(events[-1], TurnFinished) and events[-1].reason == "error"
    assert errors == []


async def test_kiro_exiting_mid_prompt_leaves_asyncio_no_unretrieved_error_to_log(
    tmp_path: Path,
) -> None:
    errors = record_loop_errors()
    exit_at = index_of(recorded("plain.jsonl"), "session/prompt") + 1
    runner, _ = make_runner(tmp_path, transcript="plain.jsonl", exit_at=exit_at, exit=3)
    with pytest.raises(Crashed):
        await run_agent(runner, launch_of(CODER))
    gc.collect()

    assert errors == []


async def test_kiro_exiting_before_answering_the_prompt_crashes_with_its_stderr(
    tmp_path: Path,
) -> None:
    exit_at = index_of(recorded("plain.jsonl"), "session/prompt") + 1
    runner, _ = make_runner(tmp_path, transcript="plain.jsonl", exit_at=exit_at, stderr="boom")
    with pytest.raises(Crashed, match=r"^boom$"):
        await run_agent(runner, launch_of(CODER))
    assert configs(tmp_path) == []


async def test_kiro_exiting_mid_prompt_without_stderr_crashes_naming_its_status(
    tmp_path: Path,
) -> None:
    exit_at = index_of(recorded("plain.jsonl"), "session/prompt") + 1
    runner, _ = make_runner(tmp_path, transcript="plain.jsonl", exit_at=exit_at, exit=3)
    with pytest.raises(Crashed) as raised:
        await run_agent(runner, launch_of(CODER))
    assert str(raised.value) == "kiro-cli exited with status 3"


async def test_unexpected_output_mid_prompt_fails_the_turn_and_stops_kiro(tmp_path: Path) -> None:
    lines = recorded("plain.jsonl")
    prompted = index_of(lines, "session/prompt") + 1
    malformed = {
        "direction": "out",
        "message": {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {"sessionId": SESSION_ID, "update": {"sessionUpdate": "tool_call"}},
        },
    }
    runner, scenario = make_runner(tmp_path, messages=[*lines[:prompted], malformed])
    with pytest.raises(RuntimeError, match="Unexpected output from kiro-cli"):
        await run_agent(runner, launch_of(CODER))

    [call] = read_calls(scenario)
    await wait_until_gone(call["pid"])


async def test_a_tool_call_failing_with_text_output_lets_the_turn_complete(
    tmp_path: Path,
) -> None:
    lines = recorded("plain.jsonl")
    prompted = index_of(lines, "session/prompt") + 1
    failed_call = {
        "direction": "out",
        "message": {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": SESSION_ID,
                "update": {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": "call-1",
                    "status": "failed",
                    "rawOutput": "Tool read failed: no such file",
                },
            },
        },
    }
    runner, _ = make_runner(tmp_path, messages=[*lines[:prompted], failed_call, *lines[prompted:]])
    events = await run_agent(runner, launch_of(CODER))

    assert (
        ToolCallFinished(
            turn_id="agent-3",
            agent_id="agent-3",
            call_id="call-1",
            output="Tool read failed: no such file",
            is_error=True,
        )
        in events
    )
    finished = events[-1]
    assert isinstance(finished, TurnFinished) and finished.reason == "completed"


async def test_a_refused_permission_is_recorded_on_the_span_and_the_turn_goes_on(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, transcript="permission-rejected.jsonl")
    span = RecordingSpan()
    with use_span(span):
        events = await run_agent(runner, launch_of(CODER))

    assert span.attributes == {AttributeKey.PERMISSION_REJECTED: "Write File"}
    assert isinstance(events[-1], TurnFinished) and events[-1].reason == "completed"


@pytest.mark.parametrize(
    "request_",
    [
        {},
        {"params": "nonsense"},
        {"params": {"toolCall": []}},
        {"params": {"toolCall": {"title": 3}}},
    ],
)
def test_a_permission_request_without_a_tool_title_names_none(request_: dict[str, Any]) -> None:
    assert read_tool_title(request_) == ""


async def test_effort_kiros_model_ignores_is_noted_once_per_role_per_session(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, transcript="plain.jsonl")
    settings = Settings(effort="high")
    assert read_notices(await run_agent(runner, launch_of(CODER, settings))) == [EFFORT_NOTE]
    second = Agent(id="agent-4", role="coder", task_id="8", token="0ther")
    assert read_notices(await run_agent(runner, launch_of(second, settings))) == []


async def test_no_effort_is_neither_sent_nor_noted(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, transcript="plain.jsonl")
    assert read_notices(await run_agent(runner, launch_of(CODER))) == []
    assert "effortLevel" not in session_new(scenario)["_meta"]["kiro"]


async def test_an_effort_is_sent_with_the_new_session(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, transcript="plain.jsonl")
    await run_agent(runner, launch_of(CODER, Settings(effort="max")))
    assert session_new(scenario)["_meta"]["kiro"]["effortLevel"] == "max"


async def test_a_conversations_first_turn_remembers_kiros_session(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, transcript="plain.jsonl")
    events = await converse(runner, launch_of(CODER), turn_id="turn-1")

    assert events[0] == TurnStarted(turn_id="turn-1", agent_id="agent-3")
    assert isinstance(events[-1], TurnFinished) and events[-1].turn_id == "turn-1"
    assert runner.conversation("agent-3") == SESSION_ID


async def test_an_agents_run_remembers_kiros_session_for_resuming_it(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, transcript="plain.jsonl")
    runner.set_conversation("agent-3", "sess-older")

    await run_agent(runner, launch_of(CODER))

    assert runner.conversation("agent-3") == SESSION_ID


async def test_a_resumed_agent_loads_its_session_and_prompts_it_with_the_launchs_prompt(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, transcript="resume-second.jsonl")
    runner.set_conversation("agent-3", SESSION_ID)

    launch = replace(launch_of(RESUMED), prompt="You were restarted.")
    events = [event async for event in runner.resume_agent(launch)]

    assert received_methods(scenario) == [
        "initialize",
        "session/load",
        "session/set_mode",
        "session/prompt",
    ]
    [call] = read_calls(scenario)
    prompt = call["received"][3]["params"]["prompt"]
    assert prompt == [{"type": "text", "text": "You were restarted."}]
    assert events[0] == TurnStarted(turn_id="agent-3", agent_id="agent-3")
    assert isinstance(events[-1], TurnFinished) and events[-1].reason == "completed"


async def test_an_agent_without_a_session_fails_to_resume_without_starting_kiro(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, transcript="plain.jsonl")

    with pytest.raises(ResumeFailed, match=r"^agent-3 has no Kiro session to resume$"):
        [event async for event in runner.resume_agent(launch_of(CODER))]

    assert read_calls(scenario) == []


async def test_a_resumed_agent_whose_session_kiro_doesnt_have_fails_without_a_prompt(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, transcript="unknown-session.jsonl")
    runner.set_conversation("agent-3", SESSION_ID)

    with pytest.raises(ResumeFailed, match=f"^Kiro has no saved conversation {SESSION_ID}$"):
        [event async for event in runner.resume_agent(launch_of(RESUMED))]

    assert "session/prompt" not in received_methods(scenario)


async def test_a_resumed_conversation_loads_its_session_then_moves_it_to_the_new_config(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, transcript="resume-second.jsonl")
    runner.set_conversation("agent-3", SESSION_ID)
    launch = launch_of(RESUMED)
    events = await converse(runner, launch, turn_id="turn-2")

    assert received_methods(scenario) == [
        "initialize",
        "session/load",
        "session/set_mode",
        "session/prompt",
    ]
    [call] = read_calls(scenario)
    load = call["received"][1]["params"]
    assert load == {"sessionId": SESSION_ID, "cwd": ".", "mcpServers": []}
    set_mode = call["received"][2]["params"]
    name = set_mode["modeId"]
    assert set_mode == {"sessionId": SESSION_ID, "modeId": name}
    assert name == name_contained_config(RESUMED.id)
    assert "n3w" in json.dumps(runner.build_home_files(launch))
    assert isinstance(events[-1], TurnFinished) and events[-1].reason == "completed"
    assert runner.conversation("agent-3") == SESSION_ID


async def test_a_resumed_conversation_gives_only_the_new_answer(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, transcript="resume-second.jsonl")
    runner.set_conversation("agent-3", SESSION_ID)
    events = await converse(runner, launch_of(RESUMED))

    texts = [event.text for event in events if isinstance(event, AssistantMessage)]
    assert texts[0].startswith("The number you asked me to remember is **7421**.")
    assert not any("I've noted" in text for text in texts)


async def test_a_resumed_conversation_notes_an_effort_its_new_configs_model_ignores(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, transcript="resume-second.jsonl")
    runner.set_conversation("agent-3", SESSION_ID)
    events = await converse(runner, launch_of(RESUMED, Settings(effort="high")))

    assert read_notices(events) == [
        "kiro's model claude-sonnet-4.5 ignores effort; coder runs without it."
    ]


async def test_a_resumed_conversation_notes_an_effort_its_loaded_model_ignores(
    tmp_path: Path,
) -> None:
    haiku = '{"value": "claude-haiku-4.5", "name": "claude-haiku-4.5"}'
    effortless = haiku.replace("}", ', "_meta": {"kiro": {"hasEffort": false}}}')
    lines = [
        json.loads(json.dumps(line).replace(haiku, effortless))
        for line in recorded("resume-second.jsonl")
        if "config_option_update" not in json.dumps(line)
    ]
    runner, _ = make_runner(tmp_path, messages=lines)
    runner.set_conversation("agent-3", SESSION_ID)
    events = await converse(runner, launch_of(RESUMED, Settings(effort="high")))

    assert read_notices(events) == [
        "kiro's model claude-haiku-4.5 ignores effort; coder runs without it."
    ]


async def test_a_resumed_conversation_without_an_effort_notes_none(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, transcript="resume-second.jsonl")
    runner.set_conversation("agent-3", SESSION_ID)
    assert read_notices(await converse(runner, launch_of(RESUMED))) == []


async def test_a_session_kiro_doesnt_have_fails_the_resume_without_a_prompt(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, transcript="unknown-session.jsonl")
    runner.set_conversation("agent-3", SESSION_ID)
    with pytest.raises(ResumeFailed, match=f"^Kiro has no saved conversation {SESSION_ID}$"):
        await converse(runner, launch_of(RESUMED))

    assert "session/prompt" not in received_methods(scenario)
    assert configs(tmp_path) == []


async def test_a_resume_whose_mcp_server_fails_fails_the_turn_without_a_prompt(
    tmp_path: Path,
) -> None:
    lines = recorded("resume-second.jsonl")
    moved = index_of_response(lines, 3) + 1
    failed = next(
        line
        for line in recorded("mcp-unreachable.jsonl")
        if line["message"].get("method") == "_kiro/mcp/status" and '"failed"' in json.dumps(line)
    )
    runner, scenario = make_runner(tmp_path, messages=[*lines[:moved], failed])
    runner.set_conversation("agent-3", SESSION_ID)
    with pytest.raises(RuntimeError, match=FETCH_FAILED):
        await converse(runner, launch_of(RESUMED))

    assert "session/prompt" not in received_methods(scenario)


async def test_a_turn_cancelled_mid_prompt_cancels_kiros_session_then_stops_it(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, transcript="cancel.jsonl")
    with pytest.raises(asyncio.CancelledError):
        await cancel_once_received(runner.run_agent(launch_of(CODER)), scenario, "session/prompt")

    [call] = read_calls(scenario)
    [cancel] = [m for m in call["received"] if m.get("method") == "session/cancel"]
    assert cancel["params"] == {"sessionId": SESSION_ID}
    await wait_until_gone(call["pid"])
    assert configs(tmp_path) == []


async def test_kiro_ignoring_a_cancel_is_stopped_once_the_grace_is_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_acp_runner, "CANCEL_GRACE", timedelta(seconds=0.2))
    runner, scenario = make_runner(tmp_path, transcript="cancel.jsonl", ignore_cancel=True)
    began = time.monotonic()
    with pytest.raises(asyncio.CancelledError):
        await cancel_once_received(runner.run_agent(launch_of(CODER)), scenario, "session/prompt")

    [call] = read_calls(scenario)
    assert has_received(scenario, "session/cancel")
    assert time.monotonic() - began < 4
    await wait_until_gone(call["pid"])


async def test_kiro_ignoring_a_cancel_is_given_the_whole_grace_from_the_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_acp_runner, "CANCEL_GRACE", timedelta(seconds=0.2))
    runner, scenario = make_runner(tmp_path, transcript="cancel.jsonl", ignore_cancel=True)
    task = await run_until_received(runner.run_agent(launch_of(CODER)), scenario, "session/prompt")
    cancelled_at = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert 0.2 <= time.monotonic() - cancelled_at < 3


async def test_kiro_ending_its_prompt_on_a_cancel_ends_the_turn_before_the_grace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_acp_runner, "CANCEL_GRACE", timedelta(seconds=30))
    runner, scenario = make_runner(tmp_path, transcript="cancel.jsonl")
    task = await run_until_received(runner.run_agent(launch_of(CODER)), scenario, "session/prompt")
    cancelled_at = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert time.monotonic() - cancelled_at < 5


async def test_cancelling_a_turn_again_during_the_grace_still_waits_it_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_acp_runner, "CANCEL_GRACE", timedelta(seconds=0.6))
    runner, scenario = make_runner(tmp_path, transcript="cancel.jsonl", ignore_cancel=True)
    task = await run_until_received(runner.run_agent(launch_of(CODER)), scenario, "session/prompt")
    task.cancel()
    await eventually(lambda: has_received(scenario, "session/cancel"))
    cancelled_again_at = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    [call] = read_calls(scenario)
    assert call["terminated_at"] - cancelled_again_at >= 0.3
    assert time.monotonic() - cancelled_again_at < 6
    await wait_until_gone(call["pid"])


async def test_a_turn_cancelled_before_its_prompt_stops_kiro_without_a_cancel(
    tmp_path: Path,
) -> None:
    lines = [
        line
        for line in recorded("plain.jsonl")
        if not (line["message"].get("method") == "_kiro/mcp/status" and "connected" in str(line))
    ]
    runner, scenario = make_runner(tmp_path, messages=lines)
    with pytest.raises(asyncio.CancelledError):
        await cancel_once_received(runner.run_agent(launch_of(CODER)), scenario, "session/new")

    [call] = read_calls(scenario)
    assert "session/cancel" not in received_methods(scenario)
    assert "session/prompt" not in received_methods(scenario)
    await wait_until_gone(call["pid"])
    assert configs(tmp_path) == []


async def test_a_cancelled_conversation_turn_still_remembers_kiros_session(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, transcript="cancel.jsonl")
    with pytest.raises(asyncio.CancelledError):
        await cancel_once_received(
            runner.converse("turn-1", launch_of(CODER)), scenario, "session/prompt"
        )

    assert runner.conversation("agent-3") == SESSION_ID


def replay_next(scenario: Path, **replayed: Any) -> None:
    agents_dir = json.loads(scenario.read_text())["agents_dir"]
    scenario.write_text(json.dumps({**replayed, "agents_dir": agents_dir}))


def methods_of(call: dict[str, Any]) -> list[str]:
    return [message.get("method", "reply") for message in call["received"]]


async def test_a_new_session_that_never_got_its_prompt_is_forgotten_for_a_new_one(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, transcript="mcp-unreachable.jsonl")
    with pytest.raises(RuntimeError, match=FETCH_FAILED):
        await converse(runner, launch_of(CODER), turn_id="turn-1")
    assert runner.conversation("agent-3") is None

    replay_next(scenario, transcript="plain.jsonl")
    events = await converse(runner, launch_of(CODER), turn_id="turn-2")

    _, second = read_calls(scenario)
    assert "session/new" in methods_of(second)
    assert "session/load" not in methods_of(second)
    assert isinstance(events[-1], TurnFinished) and events[-1].reason == "completed"
    assert runner.conversation("agent-3") == SESSION_ID


async def test_a_resumed_session_whose_mcp_server_fails_is_loaded_again_next_turn(
    tmp_path: Path,
) -> None:
    lines = recorded("resume-second.jsonl")
    moved = index_of_response(lines, 3) + 1
    runner, scenario = make_runner(tmp_path, messages=[*lines[:moved], orbit_failed_with("")])
    runner.set_conversation("agent-3", SESSION_ID)
    with pytest.raises(RuntimeError, match=UNREACHABLE):
        await converse(runner, launch_of(RESUMED), turn_id="turn-1")
    assert runner.conversation("agent-3") == SESSION_ID

    replay_next(scenario, transcript="resume-second.jsonl")
    events = await converse(runner, launch_of(RESUMED), turn_id="turn-2")

    _, second = read_calls(scenario)
    assert methods_of(second)[:2] == ["initialize", "session/load"]
    assert isinstance(events[-1], TurnFinished) and events[-1].reason == "completed"


async def test_a_conversation_turn_cancelled_waiting_for_its_mcp_server_remembers_no_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    waiting = asyncio.Event()

    async def waits_for_mcp(_: timedelta) -> None:
        waiting.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(kiro_acp_runner, "sleep_for", waits_for_mcp)
    lines = recorded("plain.jsonl")
    opened = index_of_response(lines, 2) + 1
    runner, _ = make_runner(tmp_path, messages=lines[:opened])
    task = asyncio.create_task(converse(runner, launch_of(CODER), turn_id="turn-1"))
    await asyncio.wait_for(waiting.wait(), timeout=10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert runner.conversation("agent-3") is None


def word_errors(events: list[Event]) -> list[str]:
    return [event.message for event in events if isinstance(event, ErrorOccurred)]


def list_turn_endings(events: list[Event]) -> list[str]:
    return [event.reason for event in events if isinstance(event, TurnFinished)]


async def test_the_planners_message_after_a_failed_connection_opens_a_new_session(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner_spawning(
        tmp_path, MovedSpawner(str(tmp_path)), transcript="mcp-unreachable.jsonl"
    )
    roles = {**ROLES, PLANNER: ROLES[PLANNER].model_copy(update={"runtime": KIRO})}
    session, _, _ = session_for(roles=roles, launchers={KIRO: runner})
    [error] = word_errors(await plan(session, "Plan."))
    assert error.endswith("fetch failed")

    replay_next(scenario, transcript="plain.jsonl")
    answered = await plan(session, "Plan again.")

    _, second = read_calls(scenario)
    assert "session/new" in methods_of(second)
    assert "session/load" not in methods_of(second)
    assert word_errors(answered) == []
    assert list_turn_endings(answered) == ["completed"]


async def test_a_planner_at_auto_failing_to_connect_ends_auto_with_kiros_reason(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner_spawning(
        tmp_path, MovedSpawner(str(tmp_path)), transcript="mcp-unreachable.jsonl"
    )
    roles = {**ROLES, PLANNER: ROLES[PLANNER].model_copy(update={"runtime": KIRO})}
    session, _, _ = session_for(roles=roles, launchers={KIRO: runner})
    await send(session, SetPlannerDepth(depth="auto"))
    events = await plan(session, "Plan.")
    await session.close()

    [error] = word_errors(events)
    [ended] = [event for event in events if isinstance(event, AutoEnded)]
    assert (ended.outcome, ended.reason) == (AUTO_PLANNER_FAILED, error)
    assert error.endswith("fetch failed")


def test_kiro_over_acp_can_do_what_kiro_can() -> None:
    assert KiroAcpRunner.capabilities == CAPABILITIES
    assert KiroAcpRunner.capabilities.attachments == frozenset({"text"})
    assert KiroAcpRunner.full_model_ids.matches("claude-sonnet-4.5")


def test_kiro_over_acp_reports_orbits_tools_by_their_kiro_names() -> None:
    assert KiroAcpRunner.orbit_tools["@orbit/run_check"] == "run_check"
    assert KiroAcpRunner.orbit_tools["@orbit/complete_task"] == "complete_task"


def test_kiros_runner_keeps_no_usage_totals() -> None:
    totals = {"find_last_total", "keep_total", "remember_total"}
    assert not totals & set(dir(KiroAcpRunner))


def test_kiros_failures_are_told_from_its_errors() -> None:
    runner = KiroAcpRunner(telemetry=NoTelemetry(), spawner=RecordingSpawner())
    outage = (
        "Kiro could not load the available models. (ModelRegistryUnavailableError, SERVER_ERROR)"
    )
    assert runner.failure(outage) == Failure("api_unavailable")
    assert runner.failure("The model 'x' is not available") is None


def test_sweeping_removes_the_configs_crashed_runs_left_over_a_day(tmp_path: Path) -> None:
    now = datetime(2026, 10, 25, 12, tzinfo=UTC)
    files = KiroAgentFiles(tmp_path / "agents")
    files.agents_dir.mkdir()
    old, new = files.agents_dir / "orbit-old-0a.json", files.agents_dir / "orbit-new-0b.json"
    old.write_text("{}")
    new.write_text("{}")
    stale = (now - timedelta(days=2)).timestamp()
    os.utime(old, (stale, stale))
    KiroAcpRunner(telemetry=NoTelemetry(), files=files, spawner=RecordingSpawner()).sweep(now)
    assert configs(tmp_path) == [new]


async def test_an_unreadable_message_is_recorded_whole_under_the_turns_span_when_records_are_kept(
    tmp_path: Path,
) -> None:
    telemetry = RecordingRecords("keeps records")
    runner, _ = make_runner_recording(
        tmp_path, HereSpawner(), telemetry, messages=read_opened_then_unreadable()
    )
    turn = NoSpan("turn")
    with use_span(turn), pytest.raises(RuntimeError) as raised:
        await run_agent(runner, launch_of(CODER))

    assert str(raised.value) == f"Unexpected output from kiro-cli: {UNREADABLE_SHAPE}"
    assert telemetry.given == [
        GivenRecord(
            RecordName.KIRO_UNEXPECTED_OUTPUT,
            build_unreadable_failed_call(),
            {AttributeKey.AGENT_ID: CODER.id, AttributeKey.TURN_ID: CODER.id},
            "warn",
            None,
            turn,
        )
    ]


async def test_an_unreadable_message_gives_no_record_nor_log_line_when_none_are_kept(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    telemetry = RecordingRecords("keeps none")
    runner, _ = make_runner_recording(
        tmp_path, HereSpawner(), telemetry, messages=read_opened_then_unreadable()
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(RuntimeError) as raised:
        await run_agent(runner, launch_of(CODER))

    printed = capsys.readouterr()
    assert str(raised.value) == f"Unexpected output from kiro-cli: {UNREADABLE_SHAPE}"
    assert telemetry.given == []
    assert PLANTED not in caplog.text + printed.out + printed.err


PLAIN_USAGE = Usage(credits=PLAIN_CREDITS, duration_ms=PLAIN_DURATION_MS)


class IncompleteTurns:
    def __init__(self) -> None:
        self.noted: list[str] = []

    def note(self, turn_id: str) -> None:
        self.noted.append(turn_id)


def noting_incomplete(turns: IncompleteTurns) -> AgentLaunch:
    return replace(launch_of(CODER), note_incomplete_usage=turns.note)


def plain_through_its_credits() -> list[dict[str, Any]]:
    lines = recorded("plain.jsonl")
    summary = index_of_text(lines, "turn_completion")
    return lines[: summary + 1]


def turn_endings(events: list[Event]) -> list[TurnFinished]:
    return [event for event in events if isinstance(event, TurnFinished)]


async def collect(turn: AsyncIterator[Event], seen: list[Event]) -> None:
    async for event in turn:
        seen.append(event)


async def test_kiro_crashing_after_reporting_credits_finishes_the_turn_with_them_first(
    tmp_path: Path,
) -> None:
    messages = plain_through_its_credits()
    runner, _ = make_runner(tmp_path, messages=messages, exit_at=len(messages), stderr="boom")
    turns = IncompleteTurns()
    seen: list[Event] = []

    with pytest.raises(Crashed, match=r"^boom$"):
        await collect(runner.run_agent(noting_incomplete(turns)), seen)

    assert seen[-1] == TurnFinished(
        turn_id="agent-3", agent_id="agent-3", reason="error", usage=PLAIN_USAGE
    )
    assert turn_endings(seen) == [seen[-1]]
    assert turns.noted == ["agent-3"]


async def test_an_unreadable_message_after_credits_finishes_the_turn_in_error_with_them(
    tmp_path: Path,
) -> None:
    messages = [
        *plain_through_its_credits(),
        {"direction": "out", "message": build_unreadable_failed_call()},
    ]
    runner, _ = make_runner(tmp_path, messages=messages)
    turns = IncompleteTurns()
    seen: list[Event] = []

    with pytest.raises(RuntimeError, match="Unexpected output from kiro-cli"):
        await collect(runner.run_agent(noting_incomplete(turns)), seen)

    assert turn_endings(seen) == [
        TurnFinished(turn_id="agent-3", agent_id="agent-3", reason="error", usage=PLAIN_USAGE)
    ]
    assert turns.noted == ["agent-3"]


async def test_a_turn_cancelled_after_credits_finishes_cancelled_with_them_before_the_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_acp_runner, "CANCEL_GRACE", timedelta(seconds=0.2))
    started_call = {
        "direction": "out",
        "message": {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": SESSION_ID,
                "update": {"sessionUpdate": "tool_call", "toolCallId": "c1", "title": "Reading"},
            },
        },
    }
    runner, _ = make_runner(tmp_path, messages=[*plain_through_its_credits(), started_call])
    turns = IncompleteTurns()
    seen: list[Event] = []
    task = asyncio.create_task(collect(runner.run_agent(noting_incomplete(turns)), seen))
    await eventually(lambda: calls_started(seen) != [])

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert seen[-1] == TurnFinished(
        turn_id="agent-3", agent_id="agent-3", reason="cancelled", usage=PLAIN_USAGE
    )
    assert turns.noted == ["agent-3"]


async def cancel_mid_prompt(turn: AsyncIterator[Event], scenario: Path) -> list[Event]:
    seen: list[Event] = []
    task = asyncio.create_task(collect(turn, seen))
    await eventually(lambda: has_received(scenario, "session/prompt"))
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    return seen


async def test_kiro_reporting_nothing_within_a_cancels_grace_finishes_no_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_acp_runner, "CANCEL_GRACE", timedelta(seconds=0.2))
    runner, scenario = make_runner(tmp_path, transcript="cancel.jsonl", ignore_cancel=True)
    turns = IncompleteTurns()

    seen = await cancel_mid_prompt(runner.run_agent(noting_incomplete(turns)), scenario)

    assert turn_endings(seen) == []
    assert turns.noted == []


def cancel_charging_credits(*before_summary: dict[str, Any]) -> list[dict[str, Any]]:
    """The recorded cancel, with Kiro answering ``session/cancel`` by charging the plain turn's
    credits after ``before_summary``."""
    plain = recorded("plain.jsonl")
    charged = plain[index_of_text(plain, "turn_completion")]
    lines = recorded("cancel.jsonl")
    summary = index_of_text(lines, "turn_completion")
    return [*lines[:summary], *before_summary, charged, *lines[summary + 1 :]]


async def test_credits_kiro_reports_ending_a_cancelled_run_finish_it_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_acp_runner, "CANCEL_GRACE", timedelta(seconds=30))
    runner, scenario = make_runner(tmp_path, messages=cancel_charging_credits())
    turns = IncompleteTurns()

    seen = await cancel_mid_prompt(runner.run_agent(noting_incomplete(turns)), scenario)

    assert turn_endings(seen) == [
        TurnFinished(turn_id="agent-3", agent_id="agent-3", reason="cancelled", usage=PLAIN_USAGE)
    ]
    assert turns.noted == ["agent-3"]


async def test_credits_kiro_reports_ending_a_cancelled_conversation_turn_finish_it_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_acp_runner, "CANCEL_GRACE", timedelta(seconds=30))
    runner, scenario = make_runner(tmp_path, messages=cancel_charging_credits())
    turns = IncompleteTurns()

    seen = await cancel_mid_prompt(runner.converse("turn-1", noting_incomplete(turns)), scenario)

    assert turn_endings(seen) == [
        TurnFinished(turn_id="turn-1", agent_id="agent-3", reason="cancelled", usage=PLAIN_USAGE)
    ]
    assert turns.noted == ["turn-1"]


async def test_an_unreadable_message_while_a_cancel_ends_still_leaves_the_credits_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_acp_runner, "CANCEL_GRACE", timedelta(seconds=30))
    unreadable = {"direction": "out", "message": build_unreadable_failed_call()}
    runner, scenario = make_runner(tmp_path, messages=cancel_charging_credits(unreadable))
    turns = IncompleteTurns()

    seen = await cancel_mid_prompt(runner.run_agent(noting_incomplete(turns)), scenario)

    assert [event.usage for event in turn_endings(seen)] == [PLAIN_USAGE]


async def test_credits_kiro_reports_after_a_second_cancel_in_the_grace_still_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kiro_acp_runner, "CANCEL_GRACE", timedelta(seconds=30))
    gate = tmp_path / "gate"
    os.mkfifo(gate)
    held = {"direction": "gate", "path": str(gate)}
    runner, scenario = make_runner(tmp_path, messages=cancel_charging_credits(held))
    turns = IncompleteTurns()
    seen: list[Event] = []
    task = asyncio.create_task(collect(runner.run_agent(noting_incomplete(turns)), seen))
    await eventually(lambda: has_received(scenario, "session/prompt"))
    task.cancel()
    await eventually(lambda: has_received(scenario, "session/cancel"))
    task.cancel()
    await asyncio.to_thread(gate.write_text, "open")

    with pytest.raises(asyncio.CancelledError):
        await task

    assert turn_endings(seen) == [
        TurnFinished(turn_id="agent-3", agent_id="agent-3", reason="cancelled", usage=PLAIN_USAGE)
    ]
    assert turns.noted == ["agent-3"]


async def test_kiro_crashing_before_reporting_any_credits_finishes_no_turn(
    tmp_path: Path,
) -> None:
    exit_at = index_of(recorded("plain.jsonl"), "session/prompt") + 1
    runner, _ = make_runner(tmp_path, transcript="plain.jsonl", exit_at=exit_at, exit=3)
    turns = IncompleteTurns()
    seen: list[Event] = []

    with pytest.raises(Crashed):
        await collect(runner.run_agent(noting_incomplete(turns)), seen)

    assert turn_endings(seen) == []
    assert turns.noted == []


async def test_a_turn_kiro_finishes_is_not_noted_incomplete(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, transcript="plain.jsonl")
    turns = IncompleteTurns()

    events = await run_agent(runner, noting_incomplete(turns))

    assert turn_endings(events)[-1].usage == PLAIN_USAGE
    assert turns.noted == []
