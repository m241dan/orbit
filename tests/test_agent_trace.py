import asyncio
import contextvars
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode

from orbit.agent.application.agent_trace import tool_attributes
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.desk import STOPPED_HANDLING, UNKNOWN_AGENT
from orbit.agent.application.ports import (
    CallHandler,
    ContainerPlace,
    Reply,
    StepRunner,
    TokenCheck,
    ToolLister,
)
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.verification import StepKilled, StepOutcome, StepPassed, VerificationStep
from orbit.agent.external.mcp_host import is_never_issued, list_every_tool
from orbit.execution import ignore_awaited
from orbit.protocol import (
    CODER,
    PLANNER,
    REVIEWER,
    ActivateSession,
    AddTask,
    AgentReply,
    CancelTurn,
    Event,
    RunTasks,
    SendMessage,
    TaskSpec,
    TurnEndReason,
    TurnStarted,
)
from orbit.tracing import SpanName
from tests.agent_fakes import (
    ROLES,
    ROOMY_HABITAT,
    STEP,
    Call,
    FakeHost,
    FakeTree,
    Script,
    ScriptedLauncher,
    Steps,
    build_desk,
    chats,
    checking,
    claims_done,
    claims_twice,
    close,
    events_until,
    fails_to_start,
    hangs,
    idle,
    loses_resume,
    plan,
    proposes_two,
    run,
    send,
    session_for,
    settle,
    suggests,
)
from tests.local_runtime import LocalRuntime
from tests.session_builders import on_claude, opened, saved, store_with, switching
from tests.telemetry_helpers import Traced, is_child_of, read_attributes, traceparent_of
from tests.waiting import eventually

LINT = VerificationStep(name="Lint", command=("ruff", "check"))


class ServerHost(FakeHost):
    def __init__(self) -> None:
        super().__init__()
        self._context = contextvars.Context()

    async def start(
        self,
        handler: CallHandler,
        lister: ToolLister = list_every_tool,
        is_issued: TokenCheck = is_never_issued,
    ) -> str:
        self._context = contextvars.copy_context()
        return await super().start(handler, lister, is_issued)

    async def call(self, token: str, tool: str, **arguments: Any) -> Reply:
        return await asyncio.create_task(
            super().call(token, tool, **arguments), context=self._context
        )


NO_CPU = {"orbit.verify.step.cpu_seconds": 0.0}


def in_order(spans: Sequence[ReadableSpan]) -> list[ReadableSpan]:
    return sorted(spans, key=lambda span: span.start_time or 0)


def requests(traced: Traced) -> list[ReadableSpan]:
    return in_order(traced.spans(SpanName.AGENT_REQUEST))


def tools(spans: Sequence[ReadableSpan]) -> list[str]:
    return [read_attributes(span)["orbit.agent.tool"] for span in spans]


def steps_under(traced: Traced, request: ReadableSpan) -> list[Mapping[str, Any]]:
    steps = in_order(traced.spans(SpanName.VERIFY_STEP))
    return [dict(read_attributes(step)) for step in steps if is_child_of(step, request)]


def traced_session(traced: Traced, *scripts: Script, **options: Any) -> WorkspaceHost:
    session, _, _ = session_for(*scripts, telemetry=traced.telemetry, host=ServerHost(), **options)
    return session


async def checks_twice(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("run_check", step=STEP.name)
    await call("run_check", step="Nope")
    await call("complete_task", summary="done")
    return "completed"


async def ends_in_error(call: Call) -> TurnEndReason:
    await call("get_task")
    return "error"


async def checks_until_stopped(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("run_check", step=STEP.name)
    raise AssertionError("unreachable")


def hanging_steps() -> Steps:
    """Steps whose step runs until it's stopped; its ``runs`` say once it's running."""
    steps = Steps()
    steps.gate = asyncio.Event()
    return steps


def test_tool_attributes_name_the_tools_sorted_with_their_counts_aligned() -> None:
    assert tool_attributes({"Read": 2, "Bash": 1, "Edit": 4}) == {
        "orbit.agent.tool_names": ["Bash", "Edit", "Read"],
        "orbit.agent.tool_counts": [1, 4, 2],
        "orbit.agent.tool_calls_total": 7,
    }


def test_tool_attributes_of_no_calls_are_empty() -> None:
    assert tool_attributes({}) == {
        "orbit.agent.tool_names": [],
        "orbit.agent.tool_counts": [],
        "orbit.agent.tool_calls_total": 0,
    }


async def test_a_tasks_agent_is_a_process_under_its_run_with_its_tools_tallied() -> None:
    traced = Traced()
    session, _, launcher = session_for(claims_done, telemetry=traced.telemetry, host=ServerHost())
    launcher.tool_calls = [("Edit", "Bash", "Bash", "Bash")]
    await asyncio.wait_for(run(session), 5)

    [run_span] = traced.spans(SpanName.TASK_RUN)
    [process] = traced.spans(SpanName.AGENT_PROCESS)
    assert is_child_of(process, run_span)
    assert dict(read_attributes(process)) == {
        "orbit.agent.id": "agent-1",
        "orbit.role": CODER,
        "orbit.runtime": "claude",
        "orbit.agent.skills": (),
        "orbit.agent.exit_reason": "finished",
        "orbit.agent.turns": 1,
        "orbit.agent.tool_names": ("Bash", "Edit"),
        "orbit.agent.tool_counts": (3, 1),
        "orbit.agent.tool_calls_total": 4,
        "orbit.agent.skill_files": (),
    }
    assert process.status.status_code is StatusCode.UNSET


async def test_an_agents_process_runs_on_its_roles_runtime() -> None:
    traced = Traced()
    fake = ScriptedLauncher(FakeHost(), claims_done)
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"runtime": "fake"})}
    session, _, _ = session_for(
        telemetry=traced.telemetry, host=fake.host, roles=roles, launchers={"fake": fake}
    )
    await asyncio.wait_for(run(session), 5)

    [process] = traced.spans(SpanName.AGENT_PROCESS)
    assert read_attributes(process)["orbit.runtime"] == "fake"


async def test_an_agents_calls_are_requests_under_its_process() -> None:
    traced = Traced()
    session = traced_session(traced, claims_done)
    await asyncio.wait_for(run(session), 5)

    [process] = traced.spans(SpanName.AGENT_PROCESS)
    get_task, complete_task = requests(traced)
    assert is_child_of(get_task, process) and is_child_of(complete_task, process)
    assert dict(read_attributes(get_task)) == {
        "orbit.agent.tool": "get_task",
        "orbit.agent.request.error": False,
    }
    assert tools([complete_task]) == ["complete_task"]


async def test_each_step_verifying_a_claim_is_a_span_under_its_request() -> None:
    traced = Traced()
    session = traced_session(
        traced, claims_done, verification=checking((STEP, LINT), Steps(True, True))
    )
    await asyncio.wait_for(run(session), 5)

    _, complete_task = requests(traced)
    assert steps_under(traced, complete_task) == [
        {"orbit.verify.step.name": "Unit tests", "orbit.verify.step.result": "passed", **NO_CPU},
        {"orbit.verify.step.name": "Lint", "orbit.verify.step.result": "passed", **NO_CPU},
    ]
    task_steps = [e for e in traced.task().events if e.name == "orbit.verify.step"]
    assert [(e.attributes or {})["name"] for e in task_steps] == ["Unit tests", "Lint"]


async def test_a_step_that_fails_a_claim_is_a_span_with_its_result() -> None:
    traced = Traced()
    session = traced_session(
        traced, claims_twice, verification=checking((STEP,), Steps(False, True))
    )
    await asyncio.wait_for(run(session), 5)

    _, first, second = requests(traced)
    [failed] = steps_under(traced, first)
    [passed] = steps_under(traced, second)
    assert failed["orbit.verify.step.result"] == "failed"
    assert passed["orbit.verify.step.result"] == "passed"


async def test_a_step_killed_under_an_agents_run_check_is_a_span_saying_so() -> None:
    traced = Traced()
    killed = Steps(*[StepKilled("Killed")] * 3, True)
    session = traced_session(traced, checks_twice, verification=checking((STEP,), killed))
    await asyncio.wait_for(run(session), 5)

    _, check, _, _ = requests(traced)
    assert (
        steps_under(traced, check)
        == [
            {"orbit.verify.step.name": "Unit tests", "orbit.verify.step.result": "killed", **NO_CPU}
        ]
        * 3
    )


def burning(runtime: LocalRuntime, used: timedelta, outcome: StepOutcome) -> StepRunner:
    """A step runner whose step uses ``used`` of its container's CPU and comes out as
    ``outcome``."""

    async def run(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        runtime.cpu_usage[place.container_id] = used
        return outcome

    return run


def killing_its_container(runtime: LocalRuntime) -> StepRunner:
    """A step runner whose step is killed with its container gone before it ends."""

    async def run(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        await runtime.stop(place.container_id)
        return StepKilled("Killed")

    return run


async def test_a_step_carries_the_cpu_time_its_container_used_on_its_span() -> None:
    traced, runtime = Traced(), LocalRuntime()
    steps = burning(runtime, timedelta(seconds=2.5), StepPassed("all good"))
    session = traced_session(
        traced, claims_done, verification=checking((STEP,), steps), habitat_runtime=runtime
    )
    await asyncio.wait_for(run(session), 5)

    _, complete_task = requests(traced)
    [step] = steps_under(traced, complete_task)
    assert step["orbit.verify.step.cpu_seconds"] == 2.5


async def test_a_step_killed_with_its_container_gone_has_no_cpu_time_but_says_why() -> None:
    traced, runtime = Traced(), LocalRuntime()
    session = traced_session(
        traced,
        checks_twice,
        verification=checking((STEP,), killing_its_container(runtime)),
        habitat_runtime=runtime,
    )
    await asyncio.wait_for(run(session), 5)

    _, check, _, _ = requests(traced)
    step = in_order([s for s in traced.spans(SpanName.VERIFY_STEP) if is_child_of(s, check)])[0]
    assert read_attributes(step)["orbit.verify.step.result"] == "killed"
    assert "orbit.verify.step.cpu_seconds" not in read_attributes(step)
    [unread] = [event for event in step.events if event.name == "orbit.cpu.unread"]
    assert str((unread.attributes or {})["error"]).startswith("no container local-")


async def test_a_step_whose_cpu_cant_be_read_has_no_cpu_time_but_says_why() -> None:
    traced, runtime = Traced(), LocalRuntime()
    runtime.cpu_failure = "The runner refused: request: Input tag 'cpu_use' found"
    session = traced_session(
        traced,
        claims_done,
        verification=checking((STEP,), Steps(True)),
        habitat_runtime=runtime,
    )
    await asyncio.wait_for(run(session), 5)

    _, complete_task = requests(traced)
    [step] = [s for s in traced.spans(SpanName.VERIFY_STEP) if is_child_of(s, complete_task)]
    assert dict(read_attributes(step)) == {
        "orbit.verify.step.name": "Unit tests",
        "orbit.verify.step.result": "passed",
    }
    assert [(e.name, dict(e.attributes or {})) for e in step.events] == [
        ("orbit.cpu.unread", {"error": "The runner refused: request: Input tag 'cpu_use' found"})
    ]


async def test_a_step_an_agent_runs_itself_is_a_span_under_its_request() -> None:
    traced = Traced()
    session = traced_session(
        traced, checks_twice, verification=checking((STEP,), Steps(True, True))
    )
    await asyncio.wait_for(run(session), 5)

    calls = requests(traced)
    assert tools(calls) == ["get_task", "run_check", "run_check", "complete_task"]
    _, check, unknown, complete_task = calls
    assert steps_under(traced, check) == [
        {"orbit.verify.step.name": "Unit tests", "orbit.verify.step.result": "passed", **NO_CPU}
    ]
    assert read_attributes(check)["orbit.agent.request.error"] is False
    assert steps_under(traced, unknown) == []
    assert read_attributes(unknown)["orbit.agent.request.error"] is True
    assert len(steps_under(traced, complete_task)) == 1


async def test_an_agent_whose_turn_ends_in_error_crashed() -> None:
    traced = Traced()
    session = traced_session(traced, ends_in_error)
    await asyncio.wait_for(run(session), 5)

    [process] = traced.spans(SpanName.AGENT_PROCESS)
    assert read_attributes(process)["orbit.agent.exit_reason"] == "crashed"
    assert process.status.status_code is StatusCode.UNSET


async def test_an_agent_whose_process_fails_crashed_with_the_error_status() -> None:
    traced = Traced()
    session = traced_session(traced, fails_to_start)
    await asyncio.wait_for(run(session), 5)

    [process] = traced.spans(SpanName.AGENT_PROCESS)
    assert read_attributes(process)["orbit.agent.exit_reason"] == "crashed"
    assert read_attributes(process)["orbit.agent.turns"] == 1
    assert process.status.status_code is StatusCode.ERROR
    assert process.status.description == "Could not start 'claude'."
    assert [event.name for event in process.events] == ["exception"]


async def test_an_agent_the_user_stops_was_killed() -> None:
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

    [process] = traced.spans(SpanName.AGENT_PROCESS)
    assert read_attributes(process)["orbit.agent.exit_reason"] == "killed"
    assert process.status.status_code is StatusCode.UNSET


async def test_a_record_naming_a_live_agents_token_arrives_redacted() -> None:
    traced = Traced()

    async def records_its_token(call: Call) -> TurnEndReason:
        traced.telemetry.record("orbit.test", "sent agent-token-1")
        return await claims_done(call)

    session = traced_session(traced, records_its_token, tokens="agent-token")
    await asyncio.wait_for(run(session), 5)

    [record] = traced.records("orbit.test")
    assert record.log_record.body == '"sent [redacted:orbit-token]"'


@pytest.mark.parametrize("script", [claims_done, ends_in_error, fails_to_start])
async def test_an_agents_token_is_forgotten_once_its_run_ends(script: Script) -> None:
    traced = Traced()
    hidden: list[Mapping[str, str]] = []

    async def notes_hidden(call: Call) -> TurnEndReason:
        hidden.append(traced.telemetry.hidden)
        return await script(call)

    session = traced_session(traced, notes_hidden)
    await asyncio.wait_for(run(session), 5)

    traced.close()

    assert hidden == [{"token-1": "orbit-token"}]
    assert traced.telemetry.hidden == {}


async def test_a_stopped_agents_token_is_forgotten() -> None:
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
    traced.close()

    assert traced.telemetry.hidden == {}


async def stopped_while_checking(traced: Traced, script: Script, steps: Steps) -> list[Event]:
    session = traced_session(traced, script, verification=checking((STEP,), steps))
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, RunTasks())
    await eventually(lambda: steps.runs)
    await send(session, CancelTurn())
    return await events_until(session, idle())


async def test_a_call_orbit_stops_handling_is_an_error_under_its_process() -> None:
    traced = Traced()
    events = await stopped_while_checking(traced, checks_until_stopped, hanging_steps())

    *_, reply = [event for event in events if isinstance(event, AgentReply)]
    assert (reply.text, reply.is_error) == (STOPPED_HANDLING.text, True)
    [process] = traced.spans(SpanName.AGENT_PROCESS)
    _, check = requests(traced)
    assert is_child_of(check, process)
    assert dict(read_attributes(check)) == {
        "orbit.agent.tool": "run_check",
        "orbit.agent.request.error": True,
    }
    assert check.status.status_code is StatusCode.UNSET


async def test_a_step_the_runs_end_cuts_short_is_a_span_with_no_result() -> None:
    traced = Traced()
    checking: list[asyncio.Future[Reply]] = []

    async def checks_aside(call: Call) -> TurnEndReason:
        await call("get_task")
        checking.append(asyncio.ensure_future(call("run_check", step=STEP.name)))
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    await stopped_while_checking(traced, checks_aside, hanging_steps())
    ended = await asyncio.wait_for(checking[0], 5)

    assert ended == Reply("The run ended before the check finished.", is_error=True)
    _, check = requests(traced)
    [step] = traced.spans(SpanName.VERIFY_STEP)
    assert is_child_of(step, check)
    assert dict(read_attributes(step)) == {"orbit.verify.step.name": "Unit tests", **NO_CPU}
    assert step.status.status_code is StatusCode.UNSET


def traced_plane(
    traced: Traced, *scripts: Script, **options: Any
) -> tuple[ControlPlane, ScriptedLauncher]:
    host, _, launcher = session_for(
        *scripts, telemetry=traced.telemetry, host=ServerHost(), **options
    )
    return ControlPlane(
        [host], parts=PlaneParts(telemetry=traced.telemetry, habitat=ROOMY_HABITAT)
    ), launcher


async def test_a_planner_turns_process_is_under_the_turn_with_its_calls_under_it() -> None:
    traced = Traced()
    plane, launcher = traced_plane(traced)
    launcher.planner_turns = [proposes_two]
    await send(plane, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(plane, idle("planner"))
    await close(plane)

    [turn] = traced.spans(SpanName.PLANNER_TURN)
    [process] = traced.spans(SpanName.AGENT_PROCESS)
    assert is_child_of(process, turn)
    assert read_attributes(process)["orbit.role"] == PLANNER
    assert read_attributes(process)["orbit.agent.exit_reason"] == "finished"
    assert read_attributes(process)["orbit.agent.turns"] == 1
    calls = requests(traced)
    assert tools(calls) == ["propose_task", "propose_task"]
    assert all(is_child_of(call, process) for call in calls)


async def test_a_coders_launch_carries_the_trace_context_of_its_process() -> None:
    traced = Traced()
    session, _, launcher = session_for(claims_done, telemetry=traced.telemetry, host=ServerHost())
    await asyncio.wait_for(run(session), 5)

    [process] = traced.spans(SpanName.AGENT_PROCESS)
    [launch] = launcher.launches
    assert launch.traceparent == traceparent_of(process)


async def test_a_planner_turns_launch_carries_the_trace_context_of_its_process() -> None:
    traced = Traced()
    plane, launcher = traced_plane(traced)
    launcher.planner_turns = [proposes_two]
    await send(plane, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(plane, idle("planner"))
    await close(plane)

    [process] = traced.spans(SpanName.AGENT_PROCESS)
    [launch] = launcher.launches
    assert launch.traceparent == traceparent_of(process)


async def test_without_telemetry_an_agents_launch_carries_no_trace_context() -> None:
    session, _, launcher = session_for(claims_done)
    await asyncio.wait_for(run(session), 5)

    [launch] = launcher.launches
    assert (launch.traceparent, launch.tracestate) == (None, None)


async def test_a_planner_process_ending_its_turn_in_error_crashed() -> None:
    traced = Traced()
    plane, launcher = traced_plane(traced)
    launcher.planner_turns = [proposes_two]
    launcher.planner_errors = ["API Error: 529 Overloaded"]
    await send(plane, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(plane, idle("planner"))
    await close(plane)

    [process] = traced.spans(SpanName.AGENT_PROCESS)
    assert read_attributes(process)["orbit.agent.exit_reason"] == "crashed"


async def test_a_planner_process_whose_turn_the_user_cancels_was_killed() -> None:
    traced = Traced()
    plane, launcher = traced_plane(traced)
    launcher.planner_turns = [hangs]
    await send(plane, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(plane, lambda e: isinstance(e, TurnStarted))
    await send(plane, CancelTurn(lane="planner"))
    await events_until(plane, idle("planner"))
    await close(plane)

    [turn] = traced.spans(SpanName.PLANNER_TURN)
    [process] = traced.spans(SpanName.AGENT_PROCESS)
    assert is_child_of(process, turn)
    assert read_attributes(process)["orbit.agent.exit_reason"] == "killed"
    assert read_attributes(process)["orbit.agent.turns"] == 1
    assert process.status.status_code is StatusCode.UNSET


async def test_a_planner_turn_that_cannot_resume_has_a_process_for_each_try_under_it() -> None:
    traced = Traced()
    store = store_with(saved("auth", conversations={PLANNER: on_claude("saved-1")}))
    session, launcher = switching(store, reviews=False, telemetry=traced.telemetry)
    await opened(session, ActivateSession(session="auth"))
    launcher.planner_turns = [loses_resume, chats]
    await plan(session, "Plan.")
    await session.close()

    [turn] = traced.spans(SpanName.PLANNER_TURN)
    lost, fresh = in_order(traced.spans(SpanName.AGENT_PROCESS))
    assert is_child_of(lost, turn) and is_child_of(fresh, turn)
    assert read_attributes(lost)["orbit.agent.exit_reason"] == "crashed"
    assert read_attributes(lost)["orbit.agent.turns"] == 1
    assert lost.status.status_code is StatusCode.ERROR
    assert lost.status.description == "No conversation found with session ID: saved-1"
    assert read_attributes(fresh)["orbit.agent.exit_reason"] == "finished"
    assert read_attributes(fresh)["orbit.agent.turns"] == 1
    assert fresh.status.status_code is StatusCode.UNSET


async def test_a_reviewers_process_is_under_its_review() -> None:
    traced = Traced()
    plane, _ = traced_plane(
        traced, claims_done, reviewers=(suggests(),), tree=FakeTree(), review=True
    )
    await send(plane, AddTask(task=TaskSpec(prompt="Add a flag.")))
    await send(plane, RunTasks())
    await asyncio.wait_for(settle(plane), 10)
    await close(plane)

    [review] = traced.spans(SpanName.REVIEW)
    [process] = [
        span
        for span in traced.spans(SpanName.AGENT_PROCESS)
        if read_attributes(span)["orbit.role"] == REVIEWER
    ]
    assert is_child_of(process, review)


async def test_a_call_from_an_agent_whose_process_isnt_traced_is_under_the_span_current() -> None:
    traced = Traced()

    desk, _ = build_desk(ignore_awaited, telemetry=traced.telemetry)

    class Target:
        async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply:
            return Reply("Noted.")

    agent = desk.open(Target(), CODER, "1")
    with traced.telemetry.span("outer"):
        await desk.handle(agent.token, "report_progress", {})

    [outer] = traced.spans("outer")
    [request] = traced.spans(SpanName.AGENT_REQUEST)
    assert is_child_of(request, outer)


async def test_a_call_with_a_token_orbit_doesnt_know_has_no_span() -> None:
    traced = Traced()
    desk, _ = build_desk(ignore_awaited, telemetry=traced.telemetry)

    class Target:
        async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply:
            raise AssertionError("unreachable")

    expired = desk.open(Target(), CODER, "1")
    desk.close(expired)
    with traced.telemetry.span("outer"):
        assert await desk.handle("token-unknown", "get_task", {}) == UNKNOWN_AGENT
        assert await desk.handle(expired.token, "get_task", {}) == UNKNOWN_AGENT

    assert traced.spans(SpanName.AGENT_REQUEST) == []
    assert len(traced.spans("outer")) == 1
