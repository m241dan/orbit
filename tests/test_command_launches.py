import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.pod_commands import CommandSite
from orbit.agent.application.ports import LaunchPlan, Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.command_places import NO_POD_COMMANDS
from orbit.agent.domain.trees import NotTaken
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.agent.external.skill_files import read_skill_library
from orbit.execution import ignore_awaited
from orbit.protocol import (
    ARBITER,
    CODER,
    REVIEWER,
    SCENARIO_WRITER,
    Settings,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROLES,
    RUN_COMMAND_ADVICE,
    RUN_PLACE,
    WORKSPACE,
    Call,
    build_desk,
    local_step_images,
    with_orbit_tools,
)
from tests.habitat_fakes import FakeCheckouts
from tests.pod_command_fakes import GatedSleep, RecordedSteps, TickingClock

SHELL = Settings(workspace_level="shell")


class Unanswered:
    async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply:
        raise AssertionError(f"{tool} wasn't expected")


async def launch_as(
    role: str, pod_commands: tuple[str, ...], settings: Settings = SHELL, **options: Any
) -> tuple[AgentDesk, LaunchPlan]:
    desk, _ = build_desk(ignore_awaited, pod_commands=pod_commands, **options)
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


@pytest.mark.parametrize("role", [CODER, SCENARIO_WRITER, ARBITER])
async def test_a_shell_role_in_a_listed_workspace_is_told_how_to_work_with_run_command(
    role: str,
) -> None:
    _, launch = await launch_as(role, (WORKSPACE,))

    assert launch.instructions.endswith(f"\n\n{RUN_COMMAND_ADVICE}")


async def test_a_coder_in_an_unlisted_workspace_isnt_told_of_run_command() -> None:
    _, unlisted = await launch_as(CODER, ("w-other",))

    assert RUN_COMMAND_ADVICE not in unlisted.instructions
    assert "run_command" not in unlisted.instructions


async def test_a_reviewer_in_a_listed_workspace_isnt_told_of_run_command() -> None:
    _, launch = await launch_as(REVIEWER, (WORKSPACE,), Settings())

    assert RUN_COMMAND_ADVICE not in launch.instructions


async def test_a_write_level_coder_in_a_listed_workspace_isnt_told_of_run_command() -> None:
    _, launch = await launch_as(CODER, (WORKSPACE,), Settings(workspace_level="write"))

    assert RUN_COMMAND_ADVICE not in launch.instructions


async def test_a_custom_shell_role_in_a_listed_workspace_is_told_how_to_work_with_run_command() -> (
    None
):
    auditor = with_orbit_tools(
        ROLES[CODER], ("get_task", "complete_task"), instructions="You audit the code."
    )
    roles = {**ROLES, "auditor": auditor}

    _, listed = await launch_as("auditor", (WORKSPACE,), roles=roles)
    _, unlisted = await launch_as("auditor", ("w-other",), roles=roles)

    assert listed.instructions.startswith("You audit the code.")
    assert listed.instructions.endswith(f"\n\n{RUN_COMMAND_ADVICE}")
    assert RUN_COMMAND_ADVICE not in unlisted.instructions


async def test_a_listed_coder_is_given_no_advice_to_use_rg_or_a_shell_of_its_own(
    tmp_path: Path,
) -> None:
    library = read_skill_library(str(tmp_path))

    _, launch = await launch_as(
        CODER, (WORKSPACE,), roles=read_built_in_roles(), skill_library=library
    )

    told = " ".join(launch.instructions.removesuffix(RUN_COMMAND_ADVICE).split())
    assert "`rg " not in told
    assert "grep" not in told
    assert "your shell" not in told
    assert "Bash" not in told


async def test_a_write_level_task_in_a_listed_workspace_gets_no_run_command() -> None:
    _, launch = await launch_as(CODER, (WORKSPACE,), Settings(workspace_level="write"))

    assert launch.settings.workspace_level == "write"
    assert "run_command" not in launch.tools


def site_commands(desk: AgentDesk) -> None:
    desk.command_site = CommandSite(
        local_step_images(),
        RecordedSteps([], FakeCheckouts()),
        ignore_awaited,
        TickingClock(),
        GatedSleep(),
    )


async def test_a_desk_built_with_a_listed_workspace_opens_pod_commands_for_a_shell_role() -> None:
    desk, _ = build_desk(ignore_awaited, pod_commands=("w-other", WORKSPACE))
    site_commands(desk)
    agent = desk.open(Unanswered(), CODER, "1")
    await desk.launch(agent, "Go.", SHELL, ".")
    await desk.stop()

    async with desk.enter_commands(agent, SHELL, RUN_PLACE, None) as commands:
        opened = commands is not None

    assert desk.grant_launch_tools(agent.id) == ("run_command",)
    assert opened


async def test_a_desk_built_without_a_listed_workspace_opens_no_pod_commands() -> None:
    desk, _ = build_desk(ignore_awaited, pod_commands=("w-other",))
    site_commands(desk)
    agent = desk.open(Unanswered(), CODER, "1")

    async with desk.enter_commands(agent, SHELL, RUN_PLACE, None) as commands:
        assert commands is None


async def test_entering_commands_follows_the_place_the_launch_stored() -> None:
    desk, _ = build_desk(ignore_awaited, pod_commands=(WORKSPACE,))
    site_commands(desk)
    agent = desk.open(Unanswered(), CODER, "1")
    await desk.launch(agent, "Go.", SHELL, ".")
    await desk.stop()

    async with desk.enter_commands(agent, Settings(), RUN_PLACE, None) as commands:
        assert commands is not None


async def test_a_launch_follows_the_place_its_commands_were_entered_at() -> None:
    desk, _ = build_desk(ignore_awaited, pod_commands=(WORKSPACE,))
    site_commands(desk)
    agent = desk.open(Unanswered(), CODER, "1")

    async with desk.enter_commands(agent, SHELL, RUN_PLACE, None) as commands:
        launch = await desk.launch(agent, "Go.", SHELL, ".")
        await desk.stop()

    assert commands is not None
    assert launch.settings.workspace_level == "write"
    assert desk.grant_launch_tools(agent.id) == ("run_command",)


async def test_a_listed_agent_is_listed_run_command_by_the_mcp_host() -> None:
    desk, _ = build_desk(ignore_awaited, pod_commands=(WORKSPACE,))
    agent = desk.open(Unanswered(), CODER, "1")
    await desk.launch(agent, "Go.", SHELL, ".")
    await desk.stop()

    listing = await desk.list_tools(agent.token)

    assert "run_command" in listing.orbit


async def test_closing_an_agent_forgets_that_its_launch_granted_run_command() -> None:
    desk, _ = build_desk(ignore_awaited, pod_commands=(WORKSPACE,))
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

    desk, _ = build_desk(ignore_awaited, works, pod_commands=(WORKSPACE,))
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
