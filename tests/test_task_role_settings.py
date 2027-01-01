import json
from typing import Any

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.roles import Role, RoleTools
from orbit.protocol import CODER, AddTask, Settings, TaskSpec, decode_command
from tests.agent_fakes import ACCEPTED, ROLES, events_until, send, session_for

SHELL_CODER = ROLES[CODER].model_copy(
    update={
        "model": "opus",
        "effort": "max",
        "tools": RoleTools(orbit=ROLES[CODER].tools.orbit, workspace="shell", web=False),
    }
)


async def add(role: Role, task: TaskSpec) -> WorkspaceHost:
    session, _, _ = session_for(roles={**ROLES, CODER: role})
    await send(session, AddTask(task=task))
    await events_until(session, lambda event: event == ACCEPTED)
    await session.close()
    return session


def decode_add_task(task: dict[str, Any]) -> TaskSpec:
    text = json.dumps({"command_id": "c", "payload": {"type": "add_task", "task": task}})
    payload = decode_command(text).payload
    assert isinstance(payload, AddTask)
    return payload.task


async def test_a_decoded_coder_task_sent_without_settings_carries_the_coder_roles_settings() -> (
    None
):
    session = await add(SHELL_CODER, decode_add_task({"prompt": "Add a flag.", "role": CODER}))
    [state] = session._board.tasks
    assert state.task.settings == Settings(
        model="opus", effort="max", workspace_level="shell", web=False
    )


async def test_a_decoded_coder_task_sent_with_read_settings_stays_at_read() -> None:
    task = {"prompt": "Add a flag.", "role": CODER, "settings": {"workspace_level": "read"}}
    session = await add(SHELL_CODER, decode_add_task(task))
    [state] = session._board.tasks
    assert state.task.settings == Settings()


async def test_a_coder_task_added_without_settings_carries_the_coder_roles_settings() -> None:
    session = await add(SHELL_CODER, TaskSpec(prompt="Add a flag."))
    [state] = session._board.tasks
    assert state.task.settings == Settings(
        model="opus", effort="max", workspace_level="shell", web=False
    )


async def test_a_coder_task_added_with_read_settings_stays_at_read() -> None:
    session = await add(SHELL_CODER, TaskSpec(prompt="Add a flag.", settings=Settings()))
    [state] = session._board.tasks
    assert state.task.settings == Settings()
