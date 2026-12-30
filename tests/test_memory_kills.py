import asyncio

from orbit.agent.application.ports import KilledForMemory
from orbit.protocol import ErrorOccurred, Event, Settings, TaskSpec, TurnEndReason
from orbit.protocol.models import WorkspaceLevel
from tests.agent_fakes import Call, board, plan, run, session_for
from tests.habitat_path import LOCAL_HABITATS


async def killed_for_memory(call: Call) -> TurnEndReason:
    await call("get_task")
    raise KilledForMemory("claude was killed for memory")


def task_at(level: WorkspaceLevel) -> TaskSpec:
    return TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level=level))


def errors_of(events: list[Event]) -> list[str]:
    return [event.message for event in events if isinstance(event, ErrorOccurred)]


SHELL_KILL = (
    "The agent ran out of its 4096 MB of memory and was stopped."
    " Raise memory_mb under [habitats] in Orbit's config.toml to give it more."
)


async def test_a_shell_coder_killed_for_memory_twice_ends_naming_memory_mb_and_its_size() -> None:
    session, _, launcher = session_for(killed_for_memory, killed_for_memory)

    events = await asyncio.wait_for(run(session, task_at("shell")), 5)

    assert errors_of(events) == [SHELL_KILL]
    assert len(launcher.launches) == 1 and len(launcher.resumes) == 1
    [task] = board(events)
    assert task.status == "error"
    assert SHELL_KILL in f"{task.reason}\n{task.reason_detail}"
    await session.close()


async def test_a_coder_killed_for_memory_twice_names_the_memory_mb_orbit_was_given() -> None:
    habitats = LOCAL_HABITATS.model_copy(update={"memory_mb": 3000})
    session, _, _ = session_for(killed_for_memory, killed_for_memory, path_habitats=habitats)

    events = await asyncio.wait_for(run(session, task_at("shell")), 5)

    assert errors_of(events)[0].startswith("The agent ran out of its 3000 MB of memory")
    await session.close()


async def test_a_readers_turn_killed_for_memory_twice_names_reader_memory_mb() -> None:
    session, _, _ = session_for(killed_for_memory, killed_for_memory)

    events = await asyncio.wait_for(run(session, task_at("read")), 5)

    assert errors_of(events)[0] == (
        "The agent ran out of its 512 MB of memory and was stopped."
        " Raise reader_memory_mb under [habitats] in Orbit's config.toml to give it more."
    )
    await session.close()


async def test_a_planners_turn_killed_for_memory_shows_the_same_message() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [killed_for_memory]

    events = await plan(session, "Plan a flag.")

    assert errors_of(events) == [
        "The agent ran out of its 512 MB of memory and was stopped."
        " Raise reader_memory_mb under [habitats] in Orbit's config.toml to give it more."
    ]
    await session.close()
