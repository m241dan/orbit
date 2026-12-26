import asyncio

import pytest

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.checks import describe_configured_checks
from orbit.agent.domain.config import Package, load_layered
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.machine import Bytes, Machine
from orbit.agent.domain.reviews import KnowledgeCount
from orbit.agent.domain.roles import Role
from orbit.agent.domain.triggers import Trigger
from orbit.protocol import (
    NOT_CONFIGURED,
    OVERVIEW,
    OVERVIEW_WRITER,
    UNKNOWN,
    CommandAccepted,
    CommandRefused,
    Event,
    FireTrigger,
    RunTasks,
    TaskState,
    TurnEndReason,
)
from tests.agent_fakes import (
    LINT,
    ROLES,
    SHIPPED_TRIGGERS,
    TRIGGERS,
    Call,
    FakeTree,
    board_of,
    checks_for,
    events_until,
    lane_of,
    refused,
    send,
    session_for,
)
from tests.lane_fakes import WITH_SECURITY
from tests.waiting import eventually

PROMPT = (
    "Update the project overview at docs/overview.html, with artifact sources in"
    " docs/overview-assets/, as the overview skill says."
)


def disabling_writer() -> dict[str, Role]:
    writer = ROLES[OVERVIEW_WRITER].model_copy(update={"enabled": False})
    return {**ROLES, OVERVIEW_WRITER: writer}


async def fire(session: WorkspaceHost) -> list[Event]:
    await send(session, FireTrigger(trigger=OVERVIEW))
    return await events_until(
        session, lambda event: isinstance(event, CommandAccepted | CommandRefused)
    )


def on_commits(**fields: object) -> dict[str, Trigger]:
    data = {"triggers": {OVERVIEW: {"on": "commits", "every": 20, **fields}}}
    package = Package(ROLES, TRIGGERS)
    return dict(load_layered(data, package, path="/repo/.orbit/config.toml").config.triggers)


def overriding_overview(**fields: object) -> dict[str, Trigger]:
    return {**TRIGGERS, OVERVIEW: SHIPPED_TRIGGERS[OVERVIEW].model_copy(update=fields)}


def overview_tasks(tasks: tuple[TaskState, ...]) -> list[tuple[str, str, str]]:
    return [(state.task.role, state.origin, state.task.prompt) for state in tasks]


async def test_firing_the_overview_queues_one_overview_writer_task_from_its_template() -> None:
    session, _, _ = session_for()
    events = await fire(session)
    await session.close()
    assert isinstance(events[-1], CommandAccepted)
    assert overview_tasks(board_of(session).tasks) == [(OVERVIEW_WRITER, OVERVIEW, PROMPT)]
    assert board_of(session).tasks[0].status == "pending"


async def test_firing_the_overview_again_while_its_task_is_queued_queues_nothing() -> None:
    session, _, _ = session_for()
    await fire(session)
    events = await fire(session)
    await session.close()
    assert isinstance(events[-1], CommandAccepted)
    assert len(board_of(session).tasks) == 1


async def test_firing_the_overview_while_its_task_runs_queues_nothing() -> None:
    started, gate = asyncio.Event(), asyncio.Event()

    async def writes(call: Call) -> TurnEndReason:
        await call("get_task")
        started.set()
        await gate.wait()
        await call("complete_task", summary="Write the overview")
        return "completed"

    session, _, _ = session_for(writes)
    await fire(session)
    await send(session, RunTasks())
    await asyncio.wait_for(started.wait(), 5)
    events = await fire(session)
    gate.set()
    await eventually(lambda: board_of(session).tasks[0].status != "running")
    await session.close()
    assert isinstance(events[-1], CommandAccepted)
    assert len(board_of(session).tasks) == 1


async def test_firing_the_overview_with_its_writer_disabled_is_refused_queuing_nothing() -> None:
    session, _, _ = session_for(roles=disabling_writer())
    events = await fire(session)
    await session.close()
    message = "The overview-writer role is disabled in this project's config."
    assert events[-1] == refused(NOT_CONFIGURED, message)
    assert board_of(session).tasks == ()


async def test_firing_the_overview_with_its_trigger_disabled_is_refused_as_unknown() -> None:
    off = SHIPPED_TRIGGERS[OVERVIEW].model_copy(update={"enabled": False})
    session, _, _ = session_for(triggers={**TRIGGERS, OVERVIEW: off})
    events = await fire(session)
    await session.close()
    message = (
        "No trigger 'overview'; the triggers are super-review, knowledge-review,"
        " knowledge-sweep and lessons."
    )
    assert events[-1] == refused(UNKNOWN, message)
    assert board_of(session).tasks == ()


async def test_the_overview_moved_to_commits_fired_without_reviews_queues_its_task() -> None:
    session, _, _ = session_for(triggers=on_commits())
    events = await fire(session)
    await session.close()
    assert isinstance(events[-1], CommandAccepted)
    assert overview_tasks(board_of(session).tasks) == [(OVERVIEW_WRITER, OVERVIEW, PROMPT)]


async def test_the_overview_moved_to_commits_with_a_prompt_it_accepts_fires_by_hand() -> None:
    session, _, _ = session_for(triggers=on_commits(prompt="Update the {trigger}."))
    events = await fire(session)
    await session.close()
    assert isinstance(events[-1], CommandAccepted)
    expected = [(OVERVIEW_WRITER, OVERVIEW, "Update the overview.")]
    assert overview_tasks(board_of(session).tasks) == expected


def test_the_overview_moved_to_commits_using_a_variable_its_hand_firing_lacks_is_refused() -> None:
    with pytest.raises(ConfigError, match=r"\{changed_files\} isn't a variable of manual"):
        on_commits(prompt="Update {changed_files}")


async def test_the_overview_moved_to_commits_fired_with_reviews_queues_its_task_unbooked() -> None:
    session, _, _ = session_for(triggers=on_commits(), tree=FakeTree(), review=True)
    events = await fire(session)
    await session.close()
    assert isinstance(events[-1], CommandAccepted)
    [task] = board_of(session).tasks
    assert (task.task.role, task.origin, task.queued_as) == (OVERVIEW_WRITER, OVERVIEW, "task")
    assert lane_of(session).planner.knowledge == KnowledgeCount()


async def test_the_overview_moved_to_commits_fired_again_while_queued_queues_nothing() -> None:
    session, _, _ = session_for(triggers=on_commits())
    await fire(session)
    events = await fire(session)
    await session.close()
    assert isinstance(events[-1], CommandAccepted)
    assert len(board_of(session).tasks) == 1


async def test_the_overview_moved_to_commits_with_its_writer_disabled_is_refused() -> None:
    session, _, _ = session_for(triggers=on_commits(), roles=disabling_writer())
    events = await fire(session)
    await session.close()
    message = "The overview-writer role is disabled in this project's config."
    assert events[-1] == refused(NOT_CONFIGURED, message)
    assert board_of(session).tasks == ()


async def test_the_overview_fired_for_a_role_whose_lane_starts_by_itself_runs_at_once() -> None:
    fetched = asyncio.Event()

    async def audits(call: Call) -> TurnEndReason:
        await call("get_task")
        fetched.set()
        await call("complete_task", summary="Audit the overview")
        return "completed"

    triggers = overriding_overview(role="security")
    session, _, _ = session_for(audits, roles=WITH_SECURITY, triggers=triggers)
    events = await fire(session)
    await asyncio.wait_for(fetched.wait(), 5)
    await eventually(lambda: board_of(session).tasks[0].status == "completed")
    await session.close()
    assert isinstance(events[-1], CommandAccepted)
    assert overview_tasks(board_of(session).tasks) == [("security", OVERVIEW, PROMPT)]


async def test_firing_the_overview_renders_its_checks_as_the_checks_configured_now() -> None:
    machine = Machine(cpus=4, memory=Bytes(8 * 2**30))
    triggers = overriding_overview(prompt="Update the overview. {checks}")
    session, _, _ = session_for(triggers=triggers, task_checks=(LINT,), machine=machine)
    await fire(session)
    await session.close()
    checks = describe_configured_checks(checks_for((LINT,), (), None, triggers), machine)
    [task] = board_of(session).tasks
    assert task.task.prompt == f"Update the overview. {checks}"
