import asyncio
import logging
from collections.abc import Mapping
from functools import partial
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode

from orbit.agent.application.ports import (
    Merge,
)
from orbit.agent.application.task_trace import TaskTracing
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.cgroup_memory import MemoryPeaks
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.roles import role_task
from orbit.agent.domain.verification import StepFailed, StepKilled, VerificationStep
from orbit.protocol import (
    CODER,
    AddTask,
    CancelTurn,
    RunTasks,
    Settings,
    TaskSpec,
    TurnEndReason,
    Usage,
)
from tests.agent_fakes import (
    ROLES,
    STEP,
    Call,
    FakeHost,
    FakeTree,
    FakeWriteTree,
    Script,
    ScriptedLauncher,
    Steps,
    chats,
    checking,
    claims_done,
    claims_twice,
    events_until,
    find_no_role_answer,
    gives_up,
    greeted,
    idle,
    keeps_claiming,
    run,
    send,
    session_for,
    settle,
    start,
    turns_of,
    verified,
)
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps
from tests.habitat_hosts import built, opening, proven_store
from tests.habitat_path import LOCAL_HABITATS
from tests.local_runtime import LocalRuntime
from tests.loop_quiet import quiet_within
from tests.task_clocks import NOW
from tests.telemetry_helpers import (
    Traced,
    drop_turn_memory,
    is_child_of,
    read_attributes,
    read_turn_memory,
)
from tests.waiting import eventually

LINT = VerificationStep(name="Lint", command=("ruff", "check"))

TURN_PEAKS = MemoryPeaks(convert_megabytes(900), convert_megabytes(12), 2)


def step_events(span: ReadableSpan) -> list[Mapping[str, Any]]:
    return [dict(e.attributes or {}) for e in span.events if e.name == "orbit.verify.step"]


def traced_session(traced: Traced, *scripts: Script, **options: Any) -> WorkspaceHost:
    session, _, _ = session_for(*scripts, telemetry=traced.telemetry, **options)
    return session


gives_up_contradicting = partial(gives_up, reason="The task contradicts the code.")


async def runs_checks(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("run_check", step=STEP.name)
    await call("run_check", step=STEP.name)
    await call("complete_task", summary="done")
    return "completed"


async def test_a_task_that_merges_is_one_root_span_with_its_run_as_child() -> None:
    traced = Traced()
    usages = (
        Usage(input_tokens=10, output_tokens=2, cost_usd=0.5),
        Usage(cache_creation_input_tokens=3, cache_read_input_tokens=4, cost_usd=0.25),
    )
    session, _, launcher = session_for(
        claims_done,
        telemetry=traced.telemetry,
        verification=checking((STEP, LINT), Steps(True, True)),
        tree=FakeTree(),
    )
    launcher.usages = [usages]
    await asyncio.wait_for(run(session), 5)

    assert traced.counter("orbit.cost") == [
        ({"gen_ai.request.model": "opus", "orbit.role": CODER}, 0.75)
    ]
    assert traced.counter("orbit.credits") == []
    task = traced.task()
    [run_span] = traced.spans("orbit.task.run")
    assert task.parent is None
    assert is_child_of(run_span, task)
    assert traced.spans("orbit.task.wait") == []
    steps = step_events(task)
    assert [step["name"] for step in steps] == ["Unit tests", "Lint"]
    assert {step["result"] for step in steps} == {"passed"}
    assert all(step["duration_ms"] >= 0 for step in steps)
    assert drop_turn_memory(read_attributes(task)) == {
        "orbit.workspace.id": "unregistered",
        "orbit.session.id": "session-1",
        "orbit.task.id": "1",
        "orbit.task.title": "Add a flag.",
        "orbit.role": CODER,
        "orbit.runtime": "claude",
        "gen_ai.request.model": "opus",
        "orbit.trigger": "manual",
        "orbit.task.fix_attempts": 0,
        "orbit.task.wait_ms": 0.0,
        "orbit.task.check_runs": 0,
        "orbit.verify.result": "passed",
        "orbit.verify.reuse": "no_baseline",
        "orbit.verify.reuse_detail": "",
        "orbit.verify.reuse_strays": 0,
        "orbit.merge.result": "merged",
        "orbit.checks.config_changed": False,
        "gen_ai.usage.input_tokens": 10,
        "gen_ai.usage.output_tokens": 2,
        "gen_ai.usage.cache_creation.input_tokens": 3,
        "gen_ai.usage.cache_read.input_tokens": 4,
        "orbit.cost.usd": 0.75,
        "orbit.task.status": "completed",
    }
    assert task.status.status_code is StatusCode.UNSET


async def test_a_task_that_spent_credits_records_them_on_its_span_and_as_a_metric() -> None:
    traced = Traced()
    session, _, launcher = session_for(claims_done, telemetry=traced.telemetry)
    launcher.usages = [(Usage(credits=0.5), Usage(credits=0.25))]
    await asyncio.wait_for(run(session), 5)

    spent = {"gen_ai.request.model": "opus", "orbit.role": CODER}
    assert traced.counter("orbit.credits") == [(spent, 0.75)]
    assert traced.counter("orbit.cost") == []
    assert read_attributes(traced.task())["orbit.cost.credits"] == 0.75


async def test_a_task_that_waited_for_a_coder_has_its_wait_as_a_child() -> None:
    traced = Traced()
    session = traced_session(traced, claims_done)
    await greeted(session)
    slots = session.coder_slots
    slots.cap(1)
    assert await slots.acquire("elsewhere", "session")
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, RunTasks())
    await eventually(lambda: slots.waiting > 0)
    await quiet_within(0.01)
    slots.release()
    await events_until(session, idle())

    task = traced.task()
    [wait] = traced.spans("orbit.task.wait")
    assert is_child_of(wait, task)
    assert dict(read_attributes(wait)) == {"orbit.wait.position": 1, "orbit.wait.slots_busy": 1}
    wait_ms = read_attributes(task)["orbit.task.wait_ms"]
    assert isinstance(wait_ms, float) and wait_ms > 0
    assert read_attributes(task)["orbit.task.status"] == "completed"


async def test_a_step_that_passes_after_a_fix_counts_one_fix_attempt() -> None:
    traced = Traced()
    session = traced_session(traced, claims_twice, verification=verified(Steps(False, True)))
    await asyncio.wait_for(run(session), 5)

    task = traced.task()
    assert read_attributes(task)["orbit.task.fix_attempts"] == 1
    assert read_attributes(task)["orbit.verify.result"] == "passed"
    assert read_attributes(task)["orbit.verify.failed_step"] == STEP.name
    assert [step["result"] for step in step_events(task)] == ["failed", "passed"]


async def test_a_task_that_gives_up_says_why_and_has_its_event() -> None:
    traced = Traced()
    session = traced_session(traced, gives_up_contradicting)
    await asyncio.wait_for(run(session), 5)

    task = traced.task()
    assert read_attributes(task)["orbit.task.status"] == "gave_up"
    assert read_attributes(task)["orbit.task.reason"] == "Gave up: The task contradicts the code."
    assert [event.name for event in task.events] == ["orbit.task.gave_up"]
    assert task.status.status_code is StatusCode.UNSET


async def test_a_need_for_the_habitat_has_its_event_and_a_refused_one_none() -> None:
    traced = Traced()

    async def asks_twice(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("needs_habitat", needs=[], reason="Nothing.")
        await call("needs_habitat", needs=["protoc"], reason="It compiles .proto files.")
        return "completed"

    session, _, _ = opening(
        FakeBuildRuntime(),
        PlacedSteps(),
        scripts=(asks_twice,),
        store=proven_store(),
        telemetry=traced.telemetry,
    )
    await built(session)
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, RunTasks())
    await eventually(lambda: turns_of(session).paused is not None)
    await session.close()

    assert [event.name for event in traced.task().events] == ["orbit.task.habitat_needed"]


async def test_a_step_lacking_a_program_has_the_need_for_the_habitats_event() -> None:
    traced = Traced()
    steps = PlacedSteps()
    session, _, _ = opening(
        FakeBuildRuntime(),
        steps,
        scripts=(claims_done,),
        store=proven_store(),
        telemetry=traced.telemetry,
    )
    await built(session)
    steps.outcomes["Tests"] = StepFailed("sh: 1: protoc: not found\n", 127)
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, RunTasks())
    await eventually(lambda: turns_of(session).paused is not None)
    await session.close()

    task = traced.task()
    assert [step["result"] for step in step_events(task)] == ["passed", "failed"]
    others = [event.name for event in task.events if event.name != "orbit.verify.step"]
    assert others == ["orbit.task.habitat_needed"]


async def test_a_review_of_landed_work_records_nothing_on_the_tasks_span(
    caplog: pytest.LogCaptureFixture,
) -> None:
    traced = Traced()
    session, _, _ = session_for(
        claims_done,
        reviewers=(gives_up_contradicting,),
        tree=FakeTree(),
        review=True,
        telemetry=traced.telemetry,
    )
    with caplog.at_level(logging.WARNING, logger="opentelemetry"):
        await start(session)
        await asyncio.wait_for(settle(session), 10)

    task = traced.task()
    assert read_attributes(task)["orbit.task.status"] == "completed"
    assert [event.name for event in task.events] == []
    assert caplog.records == []


async def test_a_task_that_errors_has_error_status_and_an_exception_event() -> None:
    traced = Traced()
    session = traced_session(traced, chats)
    await asyncio.wait_for(run(session), 5)

    task = traced.task()
    reason = "Error: agent-1 exited without calling get_task."
    assert read_attributes(task)["orbit.task.status"] == "error"
    assert read_attributes(task)["orbit.task.reason"] == reason
    assert task.status.status_code is StatusCode.ERROR
    assert task.status.description == reason
    [exception] = task.events
    assert exception.name == "exception"
    assert (exception.attributes or {})["exception.message"] == reason


async def test_a_task_the_user_stops_ends_cancelled() -> None:
    traced = Traced()
    working = asyncio.Event()

    async def works_forever(call: Call) -> TurnEndReason:
        await call("get_task")
        working.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    session = traced_session(traced, works_forever)
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, RunTasks())
    await asyncio.wait_for(working.wait(), 5)
    await send(session, CancelTurn())
    await events_until(session, idle())

    task = traced.task()
    assert read_attributes(task)["orbit.task.status"] == "cancelled"
    [run_span] = traced.spans("orbit.task.run")
    assert is_child_of(run_span, task)


async def test_a_task_closed_as_it_runs_ends_cancelled() -> None:
    traced = Traced()
    working = asyncio.Event()

    async def works_forever(call: Call) -> TurnEndReason:
        await call("get_task")
        working.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    session = traced_session(traced, works_forever)
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, RunTasks())
    await asyncio.wait_for(working.wait(), 5)
    await session.close()

    assert read_attributes(traced.task())["orbit.task.status"] == "cancelled"


async def test_no_attribute_holds_the_tasks_prompt() -> None:
    traced = Traced()
    session = traced_session(traced, claims_done)
    prompt = "Add a flag.\n\nThe secret body of the prompt."
    await asyncio.wait_for(run(session, TaskSpec(prompt=prompt)), 5)

    values = [str(value) for value in read_attributes(traced.task()).values()]
    assert read_attributes(traced.task())["orbit.task.title"] == "Add a flag."
    assert not any("secret body" in value for value in values)


async def test_a_task_naming_no_model_is_traced_with_none_as_it_is_launched() -> None:
    traced = Traced()
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"model": "sonnet"})}
    session, _, launcher = session_for(claims_done, telemetry=traced.telemetry, roles=roles)
    await asyncio.wait_for(run(session, TaskSpec(prompt="a", settings=Settings())), 5)

    [launch] = launcher.launches
    assert launch.settings.model is None
    assert "gen_ai.request.model" not in read_attributes(traced.task())


async def test_a_task_naming_a_model_is_traced_with_it() -> None:
    traced = Traced()
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"model": "sonnet"})}
    session, _, launcher = session_for(claims_done, telemetry=traced.telemetry, roles=roles)
    await asyncio.wait_for(run(session, TaskSpec(prompt="a", settings=Settings(model="opus"))), 5)

    [launch] = launcher.launches
    assert launch.settings.model == "opus"
    assert read_attributes(traced.task())["gen_ai.request.model"] == "opus"


async def test_a_task_orbit_queues_in_a_role_naming_a_model_is_traced_with_it() -> None:
    traced = Traced()
    coder = ROLES[CODER].model_copy(update={"model": "sonnet"})
    session, _, launcher = session_for(
        claims_done, telemetry=traced.telemetry, roles={**ROLES, CODER: coder}
    )
    await asyncio.wait_for(run(session, role_task(CODER, coder, "a")), 5)

    [launch] = launcher.launches
    assert launch.settings.model == "sonnet"
    assert read_attributes(traced.task())["gen_ai.request.model"] == "sonnet"


async def test_a_task_of_no_known_role_and_no_model_names_no_model() -> None:
    traced = Traced()
    session = traced_session(traced)
    await asyncio.wait_for(run(session, TaskSpec(prompt="a", role="nobody")), 5)

    task = traced.task()
    assert "gen_ai.request.model" not in read_attributes(task)
    assert read_attributes(task)["orbit.role"] == "nobody"


async def test_the_agents_check_runs_are_counted() -> None:
    traced = Traced()
    session = traced_session(traced, runs_checks, verification=verified(Steps(True, True, True)))
    await asyncio.wait_for(run(session), 5)

    task = traced.task()
    assert read_attributes(task)["orbit.task.check_runs"] == 2
    assert len(step_events(task)) == 1


async def test_a_check_of_every_picked_step_counts_as_one_check_run() -> None:
    async def runs_a_pass(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("run_check")
        await call("complete_task", summary="done")
        return "completed"

    traced = Traced()
    session = traced_session(traced, runs_a_pass, verification=verified(Steps(True, True)))
    await asyncio.wait_for(run(session), 5)

    assert read_attributes(traced.task())["orbit.task.check_runs"] == 1


async def test_a_merge_conflict_is_its_result_and_an_event() -> None:
    traced = Traced()
    tree = FakeTree(Merge("conflict", "The base branch conflicts."))
    session = traced_session(traced, claims_done, tree=tree)
    await asyncio.wait_for(run(session), 5)

    task = traced.task()
    assert read_attributes(task)["orbit.merge.result"] == "conflict"
    assert [event.name for event in task.events] == ["orbit.merge.conflict"]


async def test_verification_of_a_task_that_changed_nothing_is_skipped() -> None:
    traced = Traced()
    unchanged = verified(Steps(), FakeWriteTree("a", "a"))
    session = traced_session(traced, claims_done, verification=unchanged)
    await asyncio.wait_for(run(session), 5)

    assert read_attributes(traced.task())["orbit.verify.result"] == "skipped"


async def test_a_task_whose_step_is_killed_every_time_is_traced_as_killed() -> None:
    traced = Traced()
    killed = Steps(*[StepKilled("Killed")] * 3)
    session = traced_session(traced, claims_done, verification=verified(killed))
    await asyncio.wait_for(run(session), 5)

    task = traced.task()
    assert read_attributes(task)["orbit.verify.result"] == "killed"
    assert read_attributes(task)["orbit.verify.failed_step"] == STEP.name
    assert [(e["name"], e["result"]) for e in step_events(task)] == [(STEP.name, "killed")]


async def test_a_fix_task_is_its_own_trace_naming_the_task_it_fixes() -> None:
    traced = Traced()
    session = traced_session(
        traced,
        keeps_claiming,
        claims_done,
        verification=verified(Steps(False, False, True)),
        limits=Limits(max_attempts=1),
    )
    await asyncio.wait_for(run(session), 5)

    first, fix = traced.spans("orbit.task")
    assert read_attributes(first)["orbit.task.status"] == "unverified"
    assert read_attributes(first)["orbit.verify.result"] == "failed"
    assert read_attributes(first)["orbit.verify.failed_step"] == STEP.name
    assert "orbit.task.fixes" not in read_attributes(first)
    assert read_attributes(fix)["orbit.task.fixes"] == "1"
    assert read_attributes(fix)["orbit.task.status"] == "completed"
    assert fix.parent is None and fix.context is not None and first.context is not None
    assert fix.context.trace_id != first.context.trace_id


async def test_a_tasks_span_runs_on_its_roles_runtime() -> None:
    traced = Traced()
    fake = ScriptedLauncher(FakeHost(), claims_done)
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"runtime": "fake"})}
    session, _, _ = session_for(
        telemetry=traced.telemetry, host=fake.host, roles=roles, launchers={"fake": fake}
    )
    await asyncio.wait_for(run(session), 5)

    assert read_attributes(traced.task())["orbit.runtime"] == "fake"


async def test_a_task_in_a_role_the_session_doesnt_have_runs_on_no_runtime() -> None:
    traced = Traced()
    session = traced_session(traced)
    await asyncio.wait_for(run(session, TaskSpec(prompt="a", role="nobody")), 5)

    assert "orbit.runtime" not in read_attributes(traced.task())
    assert read_attributes(traced.task())["orbit.role"] == "nobody"


def test_a_bug_escaping_a_task_is_recorded_once() -> None:
    traced = Traced()
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tracing = TaskTracing(traced.telemetry, "workspace", lambda: "session", find_no_role_answer)

    with pytest.raises(RuntimeError), tracing.task(board, task_id, None):
        board.finish(task_id, "error", NOW, "Orbit hit a bug.")
        raise RuntimeError("broken")

    task = traced.task()
    assert task.status.status_code is StatusCode.ERROR
    [exception] = task.events
    assert (exception.attributes or {})["exception.message"] == "broken"
    assert read_attributes(task)["orbit.task.status"] == "error"


def test_a_task_removed_as_it_ends_has_no_ending() -> None:
    traced = Traced()
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a", settings=Settings(model="opus")))
    tracing = TaskTracing(traced.telemetry, "workspace", lambda: "session", find_no_role_answer)

    with tracing.task(board, task_id, "opus"):
        board.remove(task_id)

    task = traced.task()
    assert "orbit.task.status" not in read_attributes(task)
    assert read_attributes(task)["orbit.workspace.id"] == "workspace"


def started_task(runtime: str | None, model: str | None, *, fix: bool) -> Mapping[str, Any]:
    """The attributes a task's span starts with, as the task leaves the board before it ends."""
    traced = Traced()
    board = TaskBoard()
    first = board.add(TaskSpec(prompt="Add a flag\n\nIn detail."))
    task_id = board.add(TaskSpec(prompt="Add a flag"), fixes=first) if fix else first
    tracing = TaskTracing(traced.telemetry, "workspace", lambda: "session", lambda _: runtime)

    with tracing.task(board, task_id, model):
        board.remove(task_id)

    return read_attributes(traced.task())


TASK_IDENTITY = {
    "orbit.workspace.id": "workspace",
    "orbit.session.id": "session",
    "orbit.task.title": "Add a flag",
    "orbit.role": CODER,
    "orbit.trigger": "manual",
    "orbit.task.fix_attempts": 0,
    "orbit.task.wait_ms": 0.0,
    "orbit.task.check_runs": 0,
}


def test_a_task_knowing_no_runtime_model_or_fixes_starts_with_its_identity_and_zeros() -> None:
    assert started_task(None, None, fix=False) == {**TASK_IDENTITY, "orbit.task.id": "1"}


def test_a_task_of_known_runtime_model_and_fixes_starts_with_them_too() -> None:
    assert started_task("fake", "opus", fix=True) == {
        **TASK_IDENTITY,
        "orbit.task.id": "2",
        "orbit.runtime": "fake",
        "gen_ai.request.model": "opus",
        "orbit.task.fixes": "1",
    }


async def runs_a_secret_command(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("run_check", step=STEP.name)
    await call("complete_task", summary="echo hunter2")
    return "completed"


async def test_a_tasks_span_carries_the_memory_its_turn_used_and_none_of_its_text() -> None:
    traced = Traced()
    runtime = LocalRuntime()
    runtime.memory_use = TURN_PEAKS
    session, _, _ = session_for(
        runs_a_secret_command,
        telemetry=traced.telemetry,
        habitat_runtime=runtime,
        path_habitats=LOCAL_HABITATS.model_copy(update={"memory_mb": 3000}),
    )
    shell = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))
    await asyncio.wait_for(run(session, shell), 5)
    await session.close()

    attributes = read_attributes(traced.task())
    memory = read_turn_memory(attributes)
    assert memory.pop("orbit.turn_memory.minutes") >= 0
    assert memory == {
        "orbit.turn_memory.held_mb": 3000,
        "orbit.turn_memory.highest_anon_mb": 900,
        "orbit.turn_memory.highest_swap_mb": 12,
        "orbit.turn_memory.times_at_limit": 2,
        "orbit.turn_memory.killed": "not_killed",
    }
    assert attributes["orbit.role"] == CODER
    assert not [value for value in attributes.values() if "hunter2" in str(value)]
