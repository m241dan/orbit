"""Stray processes: each launch carries the tag its desk makes, and an agent's run takes a baseline
of its tagged processes at its first ``get_task``, against which a later scan finds strays."""

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.desk import AgentDesk, Agents
from orbit.agent.application.ports import ContainerScan, HostPlace, ProcessScanFailed, Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.stray_processes import (
    UNSCANNED,
    ProcessCheck,
    ProcessIdentity,
    ProcessScan,
    is_scanned,
)
from orbit.agent.external.claude_cli import ClaudeCliRunner
from orbit.agent.external.processes import TAGS_VARIABLE, HostSpawner
from orbit.protocol import Event, Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import Call, agents_for, claims_done
from tests.spawner_fakes import RecordingSpawner

RUNTIME = frozenset({ProcessIdentity(pid=10, start_ticks=1)})
"""The runtime and its MCP servers, up by the agent's first ``get_task``."""

BUILD = ProcessIdentity(pid=11, start_ticks=2)
"""A process the agent started and left running."""


class FakeLiveProcesses:
    """Live processes that answer each scan with the next of ``scans``, raising
    :class:`ProcessScanFailed` for :data:`UNSCANNED`, and record the tags scanned for."""

    def __init__(self, *scans: ProcessScan) -> None:
        self.scans = list(scans)
        self.tags: list[str] = []

    async def __call__(self, tag: str) -> frozenset[ProcessIdentity]:
        self.tags.append(tag)
        scan = self.scans.pop(0)
        if not is_scanned(scan):
            raise ProcessScanFailed("No /proc.")
        return scan


async def ignore(event: Event) -> None:
    """Publish ``event`` nowhere."""


class Unanswered:
    """A run that answers no call."""

    async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply:
        raise AssertionError(f"{tool} wasn't expected")


async def asks_twice(call: Call) -> TurnEndReason:
    """Fetches the task twice, then claims it done."""
    await call("get_task")
    await call("get_task")
    await call("complete_task", summary="done")
    return "completed"


async def finished_run(**options: Any) -> AgentRun:
    """A coder's run, finished, whose agent fetches its task twice; ``options`` go to
    :class:`Agents`, its processes tagged ``tag-1`` unless they say otherwise."""
    agents, _ = agents_for(asks_twice, **{"new_process_tag": lambda: "tag-1", **options})
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="a"))
    agent_run = AgentRun(task_id, Tasks(tasks, ignore), None, AgentDesk(agents, ignore))
    await asyncio.wait_for(agent_run.run(None, "."), 5)
    return agent_run


async def check_after_run(*scans: ProcessScan) -> ProcessCheck:
    """What a finished run makes of its processes, scanned as ``scans`` say."""
    agent_run = await finished_run(live_processes=FakeLiveProcesses(*scans))
    return await agent_run._run_window.check_processes()


async def test_each_launch_carries_the_tag_its_desk_makes() -> None:
    tags = iter(["tag-1", "tag-2"])
    agents, launcher = agents_for(claims_done, claims_done, new_process_tag=lambda: next(tags))
    tasks = Tasks(TaskBoard(), ignore)
    desk = AgentDesk(agents, ignore)
    for prompt in ("a", "b"):
        task_id = tasks.board.add(TaskSpec(prompt=prompt))
        await asyncio.wait_for(AgentRun(task_id, tasks, None, desk).run(None, "."), 5)

    assert [launch.process_tag for launch in launcher.launches] == ["tag-1", "tag-2"]


async def test_the_tag_a_desk_draws_reaches_the_spawner_and_the_process_environment(
    tmp_path: Path,
) -> None:
    agents, _ = agents_for(new_process_tag=lambda: "tag-7")
    desk = AgentDesk(agents, ignore)
    coder = desk.open(Unanswered(), "coder", "1")
    launch = await desk.launch(coder, "Go.", Settings(), str(tmp_path))
    await desk.stop()
    spawner = RecordingSpawner()
    with pytest.raises(RuntimeError, match=r"^Could not start 'claude-x'"):
        [e async for e in ClaudeCliRunner(("claude-x",), spawner=spawner).run_agent(launch)]
    [spawn] = spawner.spawns
    # The spawn the runner asked for, run on the host with a command that shows its tags.
    code = f"import os; print(os.environ['{TAGS_VARIABLE}'])"
    shown = (sys.executable, "-c", code)
    async with HostSpawner().spawn(shown, HostPlace(), spawn.options) as process:
        output, _ = await process.communicate(b"")
    assert (launch.process_tag, spawn.options.process_tag) == ("tag-7", "tag-7")
    assert output.decode().split()[-1] == "tag-7"


def test_agents_make_a_fresh_tag_for_each_launch() -> None:
    agents, _ = agents_for()
    assert isinstance(agents, Agents)
    first, second = agents.new_process_tag(), agents.new_process_tag()
    assert first != second
    assert len(first) == 32


async def test_the_baseline_is_taken_at_the_first_get_task_only() -> None:
    live = FakeLiveProcesses(RUNTIME)
    await finished_run(live_processes=live)
    assert live.tags == ["tag-1"]


async def test_the_baseline_processes_alone_are_clear() -> None:
    assert await check_after_run(RUNTIME, RUNTIME) == "clear"


async def test_a_process_beyond_the_baseline_is_a_stray() -> None:
    assert await check_after_run(RUNTIME, RUNTIME | {BUILD}) == "strays"


async def test_a_baseline_scan_that_fails_leaves_the_processes_unknown() -> None:
    assert await check_after_run(UNSCANNED, RUNTIME) == "unknown"


async def test_a_later_scan_that_fails_leaves_the_processes_unknown() -> None:
    assert await check_after_run(RUNTIME, UNSCANNED) == "unknown"


async def test_without_a_scanner_the_processes_are_unknown() -> None:
    agent_run = await finished_run()
    assert await agent_run._run_window.check_processes() == "unknown"


async def never_asks(call: Call) -> TurnEndReason:
    """Exits without fetching its task."""
    return "completed"


async def test_without_a_get_task_the_processes_are_unknown() -> None:
    agents, _ = agents_for(never_asks, live_processes=FakeLiveProcesses(RUNTIME))
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="a"))
    agent_run = AgentRun(task_id, Tasks(tasks, ignore), None, AgentDesk(agents, ignore))
    await asyncio.wait_for(agent_run.run(None, "."), 5)
    assert await agent_run._run_window.check_processes() == "unknown"


class FakeContainerScanner:
    """Scans each container with the next of ``scans``, raising :class:`ProcessScanFailed` for
    :data:`UNSCANNED`, recording the containers it's asked for and those it scans."""

    def __init__(self, *scans: ProcessScan) -> None:
        self.scans = list(scans)
        self.containers: list[str] = []
        self.scanned: list[str] = []

    def __call__(self, container_id: str) -> ContainerScan:
        self.containers.append(container_id)

        async def scan() -> frozenset[ProcessIdentity]:
            self.scanned.append(container_id)
            found = self.scans.pop(0)
            if not is_scanned(found):
                raise ProcessScanFailed("No container.")
            return found

        return scan


async def reports_then_finishes(call: Call) -> TurnEndReason:
    """Reports progress, fetches its task, then claims it done."""
    await call("report_progress", note="reading")
    await call("get_task")
    await call("complete_task", summary="done")
    return "completed"


async def contained_run(**options: Any) -> AgentRun:
    """A coder's run, finished, whose one turn started in the container ``c1`` and whose agent
    reports progress before fetching its task; ``options`` go to :class:`Agents`."""
    agents, _ = agents_for(reports_then_finishes, new_process_tag=lambda: "tag-1", **options)
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="a"))
    agent_run = AgentRun(task_id, Tasks(tasks, ignore), None, AgentDesk(agents, ignore))
    agent_run.start_turn("c1")
    await asyncio.wait_for(agent_run.run(None, "."), 5)
    return agent_run


async def test_a_turns_baseline_is_taken_in_its_container_at_its_first_orbit_call() -> None:
    scanner = FakeContainerScanner(RUNTIME, RUNTIME | {BUILD})
    agent_run = await contained_run(container_scanner=scanner)

    assert scanner.containers == ["c1"]
    assert scanner.scanned == ["c1"]
    assert await agent_run._run_window.check_processes() == "strays"


async def test_a_turn_without_the_desks_container_scanner_leaves_the_processes_unknown() -> None:
    agent_run = await contained_run(live_processes=FakeLiveProcesses(RUNTIME, RUNTIME))

    assert await agent_run._run_window.check_processes() == "unknown"
