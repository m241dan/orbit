import asyncio

from orbit.agent.application.ports import KilledForMemory
from orbit.agent.domain.memory import word_memory_restart
from orbit.protocol import Event, Notice, Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import Call, ScriptedLauncher, board, gives_up, run, session_for
from tests.local_runtime import LocalRuntime

SHELL_TASK = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))

RESTART_NOTICE = Notice(message=word_memory_restart("agent-1"))


async def claims_done_then_killed_for_memory(call: Call) -> TurnEndReason:
    await call("get_task")
    reply = await call("complete_task", summary="added it")
    assert "passed" in reply.text
    raise KilledForMemory("claude was killed for memory")


async def gives_up_then_killed_for_memory(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("give_up", reason="blocked")
    raise KilledForMemory("claude was killed for memory")


def find_restarts(
    events: list[Event], launcher: ScriptedLauncher, runtime: LocalRuntime
) -> tuple[int, int, bool]:
    turns = [spec for _, spec in runtime.started if spec.kind == "turn"]
    return len(launcher.resumes), len(turns), RESTART_NOTICE in events


async def test_a_turn_killed_for_memory_after_its_claim_passed_ends_completed_unresumed() -> None:
    runtime = LocalRuntime()
    session, _, launcher = session_for(claims_done_then_killed_for_memory, habitat_runtime=runtime)

    events = await asyncio.wait_for(run(session, SHELL_TASK), 5)

    assert [task.status for task in board(events)] == ["completed"]
    assert find_restarts(events, launcher, runtime) == (0, 1, False)
    await session.close()


async def test_a_turn_killed_for_memory_after_it_gave_up_ends_given_up_unresumed() -> None:
    runtime = LocalRuntime()
    session, _, launcher = session_for(gives_up_then_killed_for_memory, habitat_runtime=runtime)
    given_up, _, _ = session_for(gives_up)

    events = await asyncio.wait_for(run(session, SHELL_TASK), 5)
    expected = await asyncio.wait_for(run(given_up, SHELL_TASK), 5)

    [task] = board(events)
    [plain] = board(expected)
    assert (task.status, task.reason) == (plain.status, plain.reason)
    assert find_restarts(events, launcher, runtime) == (0, 1, False)
    await session.close()
    await given_up.close()
