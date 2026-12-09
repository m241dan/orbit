"""The task-list tools: what agents whose role grants them read of their session's task list."""

from collections.abc import Callable
from typing import Any

import pytest

from orbit.agent.application.ports import Reply
from orbit.agent.application.task_list import build_task_list_tools
from orbit.agent.domain.board import NO_PAGE, TaskBoard
from orbit.protocol import (
    PLANNER,
    Event,
    SendMessage,
    TaskSpec,
    TurnEndReason,
    TurnFinished,
)
from tests.agent_fakes import (
    ROLES,
    SURVEYOR,
    SURVEYOR_ROLE,
    Call,
    Script,
    events_until,
    run,
    send,
    session_for,
    with_orbit_tools,
)
from tests.task_clocks import NOW


def finished(agent_id: str) -> Callable[[Event], bool]:
    """Stops at agent ``agent_id``'s first TurnFinished."""
    return lambda event: isinstance(event, TurnFinished) and event.agent_id == agent_id


def calls(heard: list[Reply], *made: tuple[str, dict[str, Any]]) -> Script:
    """A turn making each call in ``made``, noting what it hears in ``heard``."""

    async def turn(call: Call) -> TurnEndReason:
        for tool, arguments in made:
            heard.append(await call(tool, **arguments))
        return "completed"

    return turn


def board_with_three() -> TaskBoard:
    """A board holding a draft, a running task and a completed one, ids 1 to 3."""
    board = TaskBoard()
    board.add_draft(TaskSpec(prompt="Draft it\n\nThe draft's body."), PLANNER)
    running = board.add(TaskSpec(prompt="Run it\n\nThe running body."))
    board.set_status(running, "running", NOW)
    done = board.add(TaskSpec(prompt="Done it\n\nThe done body."))
    board.finish(done, "completed", NOW)
    return board


async def test_the_shipped_planner_lists_an_empty_board_as_no_tasks_yet() -> None:
    heard: list[Reply] = []
    session, _, launcher = session_for()
    launcher.planner_turns = [calls(heard, ("list_tasks", {}))]
    await send(session, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(session, finished("agent-1"))
    await session.close()
    assert heard == [Reply("No tasks yet.")]


async def test_the_shipped_planner_lists_and_reads_its_own_proposal() -> None:
    heard: list[Reply] = []
    session, _, launcher = session_for()
    proposal = {"title": "Add a flag", "prompt": "Add --fast."}
    launcher.planner_turns = [
        calls(
            heard,
            ("propose_task", proposal),
            ("list_tasks", {"page": 1}),
            ("read_task", {"task_id": "1"}),
        )
    ]
    await send(session, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(session, finished("agent-1"))
    await session.close()
    line = "1 · Add a flag · draft · coder · planner"
    assert heard[1:] == [Reply(line), Reply(f"{line}\n\nAdd a flag\n\nAdd --fast.")]


async def test_a_role_without_the_task_list_tools_is_refused_them() -> None:
    heard: list[Reply] = []
    planner = with_orbit_tools(ROLES[PLANNER], ("propose_task", "report_progress"))
    session, _, launcher = session_for(roles={**ROLES, PLANNER: planner})
    launcher.planner_turns = [calls(heard, ("list_tasks", {}), ("read_task", {"task_id": "1"}))]
    await send(session, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(session, finished("agent-1"))
    await session.close()
    assert heard == [
        Reply("Your role (planner) can't use list_tasks.", is_error=True),
        Reply("Your role (planner) can't use read_task.", is_error=True),
    ]


async def test_a_project_role_granted_list_tasks_sees_its_own_sessions_board() -> None:
    heard: list[Reply] = []

    async def surveys(call: Call) -> TurnEndReason:
        await call("get_task")
        heard.append(await call("list_tasks"))
        heard.append(await call("read_task", task_id="1"))
        return "completed"

    surveyor = with_orbit_tools(SURVEYOR_ROLE, (*SURVEYOR_ROLE.tools.orbit, "list_tasks"))
    session, _, _ = session_for(surveys, roles={**ROLES, SURVEYOR: surveyor})
    await run(session, TaskSpec(prompt="Survey the code.", role=SURVEYOR))
    await session.close()
    assert heard == [
        Reply("1 · Survey the code. · running · surveyor · manual"),
        Reply("Your role (surveyor) can't use read_task.", is_error=True),
    ]


@pytest.mark.parametrize(
    ("task_id", "text"),
    [
        ("1", "1 · Draft it · draft · coder · planner\n\nDraft it\n\nThe draft's body."),
        ("2", "2 · Run it · running · coder · manual\n\nRun it\n\nThe running body."),
        ("3", "3 · Done it · completed · coder · manual\n\nDone it\n\nThe done body."),
    ],
)
async def test_read_task_gives_any_tasks_line_and_full_prompt(task_id: str, text: str) -> None:
    read = build_task_list_tools(board_with_three())["read_task"]
    assert await read({"task_id": task_id}) == Reply(text)


async def test_read_task_refuses_a_task_there_is_none_of() -> None:
    read = build_task_list_tools(board_with_three())["read_task"]
    assert await read({"task_id": "99"}) == Reply("No task with id '99'.", is_error=True)


@pytest.mark.parametrize("page", [0, "two"])
async def test_list_tasks_refuses_a_page_that_is_not_one(page: object) -> None:
    listing = build_task_list_tools(board_with_three())["list_tasks"]
    assert await listing({"page": page}) == Reply(NO_PAGE, is_error=True)


async def test_the_tools_read_the_board_afresh_and_change_nothing() -> None:
    board = board_with_three()
    tools = build_task_list_tools(board)
    before = board.tasks
    first = await tools["list_tasks"]({})
    board.add(TaskSpec(prompt="Later"))
    second = await tools["list_tasks"]({})
    await tools["read_task"]({"task_id": "4"})
    assert "4 · Later" not in first.text and "4 · Later · pending" in second.text
    assert board.tasks[:3] == before
