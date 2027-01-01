import asyncio

from orbit.agent.application.ports import KilledForMemory
from orbit.agent.application.span_usage import usage_attributes
from orbit.protocol import CODER, Settings, TaskSpec, TurnEndReason, Usage
from tests.agent_fakes import ROLES, Call, board, claims_done, run, session_for
from tests.telemetry_helpers import Traced, read_attributes

SHELL_TASK = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))

KILLED = Usage(input_tokens=1000, output_tokens=200, cache_read_input_tokens=5000)
RESUMED = Usage(input_tokens=300, output_tokens=40, cache_creation_input_tokens=70, cost_usd=1.25)
STOPPED = Usage(input_tokens=80, output_tokens=9, cache_read_input_tokens=600)


async def killed_for_memory(call: Call) -> TurnEndReason:
    await call("get_task")
    raise KilledForMemory("claude was killed for memory")


async def works_until_stopped(call: Call) -> TurnEndReason:
    await call("get_task")
    await asyncio.Event().wait()
    raise AssertionError("unreachable")


async def lingers_after_claiming(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("complete_task", summary="done")
    await asyncio.Event().wait()
    raise AssertionError("unreachable")


async def test_a_run_killed_for_memory_and_resumed_records_both_segments_on_task_and_span() -> None:
    traced = Traced()
    session, _, launcher = session_for(killed_for_memory, claims_done, telemetry=traced.telemetry)
    launcher.stopped_usages = [KILLED]
    launcher.usages = [(RESUMED,)]

    events = await asyncio.wait_for(run(session, SHELL_TASK), 5)
    await session.close()

    [task] = board(events)
    assert task.status == "completed"
    assert task.usage == KILLED + RESUMED
    assert task.usage.cost_usd >= RESUMED.cost_usd
    assert usage_attributes(task.usage).items() <= read_attributes(traced.task()).items()


async def test_a_run_stopped_by_its_time_limit_records_what_its_turn_reported() -> None:
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"timeout_minutes": 0.002})}
    session, _, launcher = session_for(works_until_stopped, roles=roles)
    launcher.stopped_usages = [STOPPED]

    events = await asyncio.wait_for(run(session), 5)
    await session.close()

    [task] = board(events)
    assert task.status == "error"
    assert task.usage == STOPPED


async def test_a_run_stopped_after_its_exit_grace_records_what_its_turn_reported() -> None:
    session, _, launcher = session_for(lingers_after_claiming, exit_grace=0.01)
    launcher.stopped_usages = [STOPPED]

    events = await asyncio.wait_for(run(session), 5)
    await session.close()

    [task] = board(events)
    assert task.status == "completed"
    assert task.usage == STOPPED
