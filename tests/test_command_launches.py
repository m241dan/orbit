import asyncio
from dataclasses import replace
from typing import Any

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import LaunchPlan, Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.command_places import NO_POD_COMMANDS
from orbit.agent.domain.trees import NotTaken
from orbit.execution import ignore_awaited
from orbit.protocol import ARBITER, CODER, SCENARIO_WRITER, Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import RUN_PLACE, WORKSPACE, Call, build_desk

SHELL = Settings(workspace_level="shell")


class Unanswered:
    async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply:
        raise AssertionError(f"{tool} wasn't expected")


async def launch_as(
    role: str, pod_commands: tuple[str, ...], settings: Settings = SHELL
) -> tuple[AgentDesk, LaunchPlan]:
    desk, _ = build_desk(ignore_awaited)
    desk.pod_commands = pod_commands
    agent = desk.open(Unanswered(), role, "1")
    launch = await desk.launch(agent, "Go.", settings, ".")
    await desk.stop()
    return desk, launch


@pytest.mark.parametrize("role", [CODER, SCENARIO_WRITER, ARBITER])
async def test_a_shell_role_in_a_listed_workspace_is_launched_at_write_with_run_command(
    role: str,
) -> None:
    _, launch = await launch_as(role, (WORKSPACE,))

    assert launch.settings.workspace_level == "write"
    assert launch.tools[-1] == "run_command"


@pytest.mark.parametrize("role", [CODER, SCENARIO_WRITER, ARBITER])
async def test_a_shell_role_in_an_unlisted_workspace_is_launched_as_with_no_workspace_listed(
    role: str,
) -> None:
    _, unlisted = await launch_as(role, ("w-other",))
    _, unset = await launch_as(role, ())

    assert unlisted.settings.workspace_level == "shell"
    assert "run_command" not in unlisted.tools
    assert replace(unlisted, process_tag="") == replace(unset, process_tag="")


async def test_a_write_level_task_in_a_listed_workspace_gets_no_run_command() -> None:
    _, launch = await launch_as(CODER, (WORKSPACE,), Settings(workspace_level="write"))

    assert launch.settings.workspace_level == "write"
    assert "run_command" not in launch.tools


async def test_a_listed_agent_is_listed_run_command_by_the_mcp_host() -> None:
    desk, _ = build_desk(ignore_awaited)
    desk.pod_commands = (WORKSPACE,)
    agent = desk.open(Unanswered(), CODER, "1")
    await desk.launch(agent, "Go.", SHELL, ".")
    await desk.stop()

    listing = await desk.list_tools(agent.token)

    assert "run_command" in listing.orbit


async def test_closing_an_agent_forgets_that_its_launch_granted_run_command() -> None:
    desk, _ = build_desk(ignore_awaited)
    desk.pod_commands = (WORKSPACE,)
    agent = desk.open(Unanswered(), CODER, "1")
    await desk.launch(agent, "Go.", SHELL, ".")
    await desk.stop()

    desk.close(agent)

    assert desk.grant_launch_tools(agent.id) == ()


async def test_a_granted_run_command_without_a_place_to_run_it_says_so() -> None:
    fetched = asyncio.Event()

    async def works(call: Call) -> TurnEndReason:
        await call("get_task")
        fetched.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    desk, _ = build_desk(ignore_awaited, works)
    desk.pod_commands = (WORKSPACE,)
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="a", role=CODER, settings=SHELL))
    agent_run = AgentRun(task_id, Tasks(tasks, ignore_awaited), None, desk)
    running = asyncio.create_task(agent_run.run(NotTaken(), ".", place=RUN_PLACE))
    try:
        await asyncio.wait_for(fetched.wait(), 5)
        reply = await agent_run.handle("run_command", {"command": "ls"})
        refused = await agent_run.handle("run_command", {"command": ""})
    finally:
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    assert reply == Reply(NO_POD_COMMANDS, is_error=True)
    assert refused == Reply("command must be a shell command line.", is_error=True)
