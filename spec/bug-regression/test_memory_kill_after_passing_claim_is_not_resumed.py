import asyncio

from orbit.agent.application.ports import KilledForMemory
from orbit.agent.domain.memory import word_memory_restart
from orbit.protocol import Notice, Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import Call, board, run, session_for
from tests.local_runtime import LocalRuntime

SHELL_TASK = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))


async def claims_done_then_killed_for_memory(call: Call) -> TurnEndReason:
    await call("get_task")
    reply = await call("complete_task", summary="added it")
    assert "passed" in reply.text
    raise KilledForMemory("claude was killed for memory")


async def test_a_turn_killed_for_memory_after_its_claim_passed_is_not_resumed() -> None:
    runtime = LocalRuntime()
    session, _, launcher = session_for(claims_done_then_killed_for_memory, habitat_runtime=runtime)

    events = await asyncio.wait_for(run(session, SHELL_TASK), 15)

    assert [task.status for task in board(events)] == ["completed"]
    turns = [spec for _, spec in runtime.started if spec.kind == "turn"]
    restart_notice = Notice(message=word_memory_restart("agent-1"))
    assert (launcher.resumes, len(turns), restart_notice in events) == ([], 1, False)
    await session.close()
