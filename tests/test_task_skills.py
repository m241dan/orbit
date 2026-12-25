from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.skills import Skill, SkillLibrary
from orbit.protocol import (
    UNKNOWN,
    AddTask,
    Command,
    CommandAccepted,
    CommandRefused,
    EditTask,
    Event,
    TaskListChanged,
    TaskSpec,
)
from tests.agent_fakes import ACCEPTED, events_until, put_on_board, refused, send, session_for

LIBRARY = SkillLibrary(
    skills={
        name: Skill(name=name, description=f"{name}.", body=f"Be {name}.\n", files={})
        for name in ("python", "application", "cpp")
    }
)

PYTON = "Task skills names pyton, which isn't a skill; the skills are application, cpp, python."


async def answer_to(session: WorkspaceHost, command: Command) -> list[Event]:
    await send(session, command)
    return await events_until(session, answered)


def answered(event: Event) -> bool:
    return isinstance(event, CommandAccepted | CommandRefused)


async def test_a_task_added_naming_a_skill_that_isnt_one_is_refused_adding_nothing() -> None:
    session, _, _ = session_for(skill_library=LIBRARY)
    task = TaskSpec(prompt="a", skills=("python", "pyton"))
    events = await answer_to(session, AddTask(task=task))
    await session.close()
    assert events[-1] == refused(UNKNOWN, PYTON)
    assert not any(isinstance(event, TaskListChanged) for event in events)
    assert session._board.tasks == ()


async def test_a_task_added_naming_skills_there_are_is_added_with_them() -> None:
    session, _, _ = session_for(skill_library=LIBRARY)
    task = TaskSpec(prompt="a", skills=("python", "application"))
    events = await answer_to(session, AddTask(task=task))
    await session.close()
    assert events[-1] == ACCEPTED
    [state] = session._board.tasks
    assert state.task.skills == ("python", "application")


async def test_a_task_edited_to_a_skill_that_isnt_one_is_refused_leaving_it_unchanged() -> None:
    session, _, _ = session_for(skill_library=LIBRARY)
    put_on_board(session, TaskSpec(prompt="a", skills=("python",)))
    [state] = session._board.tasks
    edited = TaskSpec(prompt="b", skills=("pyton",))
    events = await answer_to(session, EditTask(task_id=state.id, task=edited))
    await session.close()
    assert events[-1] == refused(UNKNOWN, PYTON)
    assert session._board.get(state.id) == state


async def test_a_task_edited_to_skills_there_are_takes_them() -> None:
    session, _, _ = session_for(skill_library=LIBRARY)
    put_on_board(session, TaskSpec(prompt="a", skills=("python", "application")))
    [state] = session._board.tasks
    edited = TaskSpec(prompt="a", skills=("python", "cpp"))
    events = await answer_to(session, EditTask(task_id=state.id, task=edited))
    await session.close()
    assert events[-1] == ACCEPTED
    assert session._board.get(state.id).task.skills == ("python", "cpp")


async def test_a_task_naming_no_skills_is_added_in_a_session_without_any() -> None:
    session, _, _ = session_for()
    events = await answer_to(session, AddTask(task=TaskSpec(prompt="a")))
    await session.close()
    assert events[-1] == ACCEPTED
