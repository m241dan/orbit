import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any, Literal

import pytest
from opentelemetry.trace import StatusCode

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.agent_trace import AgentTracing
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.ports import AgentLaunch, Publish, Reply
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.trees import NotTaken
from orbit.execution import ignore_awaited
from orbit.protocol import (
    CODER,
    PLANNER,
    AddTask,
    AssistantMessage,
    Event,
    EventEnvelope,
    RunTasks,
    SendMessage,
    Settings,
    TaskSpec,
    TurnEndReason,
    TurnFinished,
    TurnStarted,
    Usage,
)
from orbit.tracing import NoSpan, NoTelemetry, SpanName, Telemetry, current_span
from tests.agent_fakes import (
    ROLES,
    ROOMY_HABITAT,
    RUN_PLACE,
    Call,
    FakeHost,
    ScriptedLauncher,
    build_desk,
    chats,
    claims_done,
    close,
    events_until,
    frontend,
    idle,
    loses_resume,
    proposes_two,
    send,
    session_for,
)
from tests.local_runtime import LocalRuntime
from tests.telemetry_helpers import Traced, is_child_of, read_attributes, traceparent_of
from tests.waiting import eventually

USAGE = Usage(input_tokens=10, output_tokens=5, cache_read_input_tokens=3, cost_usd=0.25)
USAGE_ATTRIBUTES = {
    "gen_ai.usage.input_tokens": 10,
    "gen_ai.usage.output_tokens": 5,
    "gen_ai.usage.cache_creation.input_tokens": 0,
    "gen_ai.usage.cache_read.input_tokens": 3,
    "orbit.cost.usd": 0.25,
}
AGENT = Agent(id="agent-1", role=CODER, task_id="t", token="token-1")


class TurnsLauncher(ScriptedLauncher):
    def __init__(self, host: FakeHost, turns: list[tuple[str, TurnEndReason]]) -> None:
        super().__init__(host, claims_done)
        self.turns = turns

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        agent = launch.agent

        async def call(tool: str, **arguments: Any) -> Reply:
            return await self.host.call(agent.token, tool, **arguments)

        for n, (turn_id, reason) in enumerate(self.turns):
            yield TurnStarted(turn_id=turn_id, agent_id=agent.id)
            yield AssistantMessage(turn_id=turn_id, text="on it", agent_id=agent.id)
            if n == 0:
                await self.scripts.pop(0)(call)
            yield TurnFinished(turn_id=turn_id, agent_id=agent.id, reason=reason, usage=USAGE)


class UncountedLauncher(TurnsLauncher):
    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        async for event in super().run_agent(launch):
            if isinstance(event, TurnFinished):
                launch.note_incomplete_usage(event.turn_id)
            yield event


class BurningLauncher(TurnsLauncher):
    """Each turn uses :data:`BURNED` more of its container's CPU than it had, as ``runtime``
    counts it."""

    def __init__(
        self, host: FakeHost, turns: list[tuple[str, TurnEndReason]], runtime: LocalRuntime
    ) -> None:
        super().__init__(host, turns)
        self.runtime = runtime

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        container_id = launch.place.container_id
        async for event in super().run_agent(launch):
            if isinstance(event, TurnFinished):
                used = self.runtime.cpu_usage.get(container_id, timedelta())
                self.runtime.cpu_usage[container_id] = used + BURNED
            yield event


BURNED = timedelta(seconds=1.5)

Ending = Literal["ends", "raises"]


class AgentLost(Exception):
    pass


def burn(runtime: LocalRuntime, container_id: str) -> None:
    runtime.cpu_usage[container_id] = runtime.cpu_usage.get(container_id, timedelta()) + BURNED


def end_events(ending: Ending) -> None:
    if ending == "raises":
        raise AgentLost("The agent's events broke off")


class OpenEndedLauncher(TurnsLauncher):
    """Its agent starts turn ``t1``, uses :data:`BURNED` of its container's CPU, as ``runtime``
    counts it, and claims done, then its events end as ``ending`` says, with the turn open."""

    def __init__(self, host: FakeHost, runtime: LocalRuntime, ending: Ending) -> None:
        super().__init__(host, [])
        self.runtime = runtime
        self.ending = ending

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        agent = launch.agent

        async def call(tool: str, **arguments: Any) -> Reply:
            return await self.host.call(agent.token, tool, **arguments)

        yield TurnStarted(turn_id="t1", agent_id=agent.id)
        burn(self.runtime, launch.place.container_id)
        await self.scripts.pop(0)(call)
        end_events(self.ending)


class OpenEndedPlanner(ScriptedLauncher):
    """Each planner turn starts, uses :data:`BURNED` of its container's CPU, as ``runtime``
    counts it, then its events end as ``ending`` says, with the turn open."""

    def __init__(self, host: FakeHost, runtime: LocalRuntime, ending: Ending) -> None:
        super().__init__(host)
        self.runtime = runtime
        self.ending = ending

    async def converse(self, turn_id: str, launch: AgentLaunch) -> AsyncIterator[Event]:
        yield TurnStarted(turn_id=turn_id, agent_id=launch.agent.id)
        burn(self.runtime, launch.place.container_id)
        end_events(self.ending)


STALLED = "Still thinking."


class StallingLauncher(TurnsLauncher):
    """Its agent starts turn ``t1``, uses :data:`BURNED` of its container's CPU, as ``runtime``
    counts it, and says :data:`STALLED`, with the turn open."""

    def __init__(self, host: FakeHost, runtime: LocalRuntime) -> None:
        super().__init__(host, [])
        self.runtime = runtime

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        agent_id = launch.agent.id
        yield TurnStarted(turn_id="t1", agent_id=agent_id)
        burn(self.runtime, launch.place.container_id)
        yield AssistantMessage(turn_id="t1", text=STALLED, agent_id=agent_id)


class StallingPlanner(ScriptedLauncher):
    """Each planner turn starts, uses :data:`BURNED` of its container's CPU, as ``runtime``
    counts it, and says :data:`STALLED`, with the turn open."""

    def __init__(self, host: FakeHost, runtime: LocalRuntime) -> None:
        super().__init__(host)
        self.runtime = runtime

    async def converse(self, turn_id: str, launch: AgentLaunch) -> AsyncIterator[Event]:
        agent_id = launch.agent.id
        yield TurnStarted(turn_id=turn_id, agent_id=agent_id)
        burn(self.runtime, launch.place.container_id)
        yield AssistantMessage(turn_id=turn_id, text=STALLED, agent_id=agent_id)


def stall_publishing(stalled: asyncio.Event) -> Publish:
    """A publish that never finishes publishing :data:`STALLED`, setting ``stalled`` once it's
    stuck there, and drops every other event."""

    async def publish(event: Event) -> None:
        if isinstance(event, AssistantMessage) and event.text == STALLED:
            stalled.set()
            await asyncio.Event().wait()

    return publish


def build_stalling_desk(telemetry: Telemetry, stalled: asyncio.Event) -> AgentDesk:
    runtime = LocalRuntime()
    launcher = StallingLauncher(FakeHost(), runtime)
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"runtime": "fake"})}
    desk, _ = build_desk(
        stall_publishing(stalled),
        telemetry=telemetry,
        roles=roles,
        launchers={"fake": launcher},
    )
    desk.run_site = RunSite(runtime, addresses=RunAddresses())
    return desk


def turns_session(
    telemetry: Telemetry,
    turns: list[tuple[str, TurnEndReason]],
    kind: type[TurnsLauncher] = TurnsLauncher,
) -> tuple[WorkspaceHost, TurnsLauncher]:
    launcher = kind(FakeHost(), turns)
    return launched_session(telemetry, launcher, LocalRuntime()), launcher


def launched_session(
    telemetry: Telemetry, launcher: TurnsLauncher, runtime: LocalRuntime
) -> WorkspaceHost:
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"runtime": "fake"})}
    session, _, _ = session_for(
        telemetry=telemetry,
        host=launcher.host,
        roles=roles,
        launchers={"fake": launcher},
        habitat_runtime=runtime,
    )
    return session


async def run_enveloped(session: WorkspaceHost) -> list[EventEnvelope]:
    await send(session, AddTask(task=TaskSpec(prompt="Add a flag.")))
    await send(session, RunTasks())
    done = idle()
    sent: list[EventEnvelope] = []

    async def collect() -> None:
        async for envelope in frontend(session).events():
            sent.append(envelope)
            if done(envelope.payload):
                return

    await asyncio.wait_for(collect(), 5)
    return sent


def of_turn(sent: list[EventEnvelope], turn_id: str) -> list[EventEnvelope]:
    return [e for e in sent if getattr(e.payload, "turn_id", None) == turn_id]


async def test_a_coders_turn_is_a_span_under_its_process_carried_by_its_events() -> None:
    traced = Traced()
    session, _ = turns_session(traced.telemetry, [("t1", "completed")])
    sent = await run_enveloped(session)
    await close(session)

    [process] = traced.spans(SpanName.AGENT_PROCESS)
    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert is_child_of(turn, process)
    assert dict(read_attributes(turn)) == {
        "orbit.turn.id": "t1",
        "orbit.agent.id": "agent-1",
        "orbit.role": CODER,
        "orbit.runtime": "fake",
        "orbit.turn.reason": "completed",
        "orbit.turn.cpu_seconds": 0.0,
        **USAGE_ATTRIBUTES,
    }
    assert turn.status.status_code is StatusCode.UNSET
    events = of_turn(sent, "t1")
    assert [type(e.payload) for e in events] == [TurnStarted, AssistantMessage, TurnFinished]
    assert {e.traceparent for e in events} == {traceparent_of(turn)}


async def test_a_turn_its_runtime_finished_uncounted_is_marked_incomplete_on_its_span() -> None:
    traced = Traced()
    session, _ = turns_session(traced.telemetry, [("t1", "cancelled")], UncountedLauncher)
    await run_enveloped(session)
    await close(session)

    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert read_attributes(turn)["orbit.turn.usage_incomplete"] is True
    assert read_attributes(turn)["gen_ai.usage.input_tokens"] == 10


def test_incomplete_usage_noted_for_another_turn_leaves_the_open_turn_unmarked() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        process.note_incomplete_usage("t0")
        with process.trace_publishing(TurnStarted(turn_id="t1", agent_id=AGENT.id)):
            pass
        process.note_incomplete_usage("t0")

    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert "orbit.turn.usage_incomplete" not in read_attributes(turn)


async def test_each_turn_carries_the_cpu_time_its_container_used_over_it() -> None:
    traced, runtime = Traced(), LocalRuntime()
    launcher = BurningLauncher(FakeHost(), [("t1", "completed"), ("t2", "completed")], runtime)
    session = launched_session(traced.telemetry, launcher, runtime)
    await run_enveloped(session)
    await close(session)

    used = {
        read_attributes(span)["orbit.turn.id"]: read_attributes(span)["orbit.turn.cpu_seconds"]
        for span in traced.spans(SpanName.AGENT_TURN)
    }
    assert used == {"t1": 1.5, "t2": 1.5}


@pytest.mark.parametrize("ending", ["ends", "raises"])
async def test_a_turn_open_as_its_agents_events_end_carries_the_cpu_time_used_up_to_then(
    ending: Ending,
) -> None:
    traced, runtime = Traced(), LocalRuntime()
    launcher = OpenEndedLauncher(FakeHost(), runtime, ending)
    session = launched_session(traced.telemetry, launcher, runtime)
    await run_enveloped(session)
    await close(session)

    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert read_attributes(turn)["orbit.turn.reason"] == "unfinished"
    assert read_attributes(turn)["orbit.turn.cpu_seconds"] == 1.5


async def test_a_turn_open_as_its_run_is_stopped_mid_publish_carries_the_cpu_time_used() -> None:
    traced, stalled = Traced(), asyncio.Event()
    desk = build_stalling_desk(traced.telemetry, stalled)
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="Add a flag."))
    agent_run = AgentRun(task_id, Tasks(board, ignore_awaited), None, desk)
    running = asyncio.create_task(agent_run.run(NotTaken(), ".", place=RUN_PLACE))
    await asyncio.wait_for(stalled.wait(), 5)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(running, 5)

    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert read_attributes(turn)["orbit.turn.reason"] == "unfinished"
    assert read_attributes(turn)["orbit.turn.cpu_seconds"] == 1.5


async def test_a_turn_whose_cpu_cant_be_read_has_no_cpu_time_but_says_why() -> None:
    traced, runtime = Traced(), LocalRuntime()
    runtime.cpu_failure = "The runner couldn't carry out the request: no cpu.stat"
    launcher = TurnsLauncher(FakeHost(), [("t1", "completed")])
    session = launched_session(traced.telemetry, launcher, runtime)
    await run_enveloped(session)
    await close(session)

    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert "orbit.turn.cpu_seconds" not in read_attributes(turn)
    assert [(e.name, dict(e.attributes or {})) for e in turn.events] == [
        ("orbit.cpu.unread", {"error": "The runner couldn't carry out the request: no cpu.stat"})
    ]


def test_cpu_time_noted_for_another_turn_leaves_the_open_turn_without_it() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        with process.trace_publishing(TurnStarted(turn_id="t1", agent_id=AGENT.id)):
            pass
        process.note_turn_cpu("t0", BURNED)

    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert "orbit.turn.cpu_seconds" not in read_attributes(turn)


async def test_two_turns_are_sibling_spans_in_order() -> None:
    traced = Traced()
    session, _ = turns_session(traced.telemetry, [("t1", "completed"), ("t2", "completed")])
    await run_enveloped(session)
    await close(session)

    [process] = traced.spans(SpanName.AGENT_PROCESS)
    first, second = sorted(traced.spans(SpanName.AGENT_TURN), key=lambda s: s.start_time or 0)
    assert [read_attributes(first)["orbit.turn.id"], read_attributes(second)["orbit.turn.id"]] == [
        "t1",
        "t2",
    ]
    assert is_child_of(first, process) and is_child_of(second, process)
    assert (first.end_time or 0) <= (second.start_time or 0)


def test_events_outside_a_turn_are_published_under_the_process() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        said = AssistantMessage(turn_id="t0", text="hello", agent_id=AGENT.id)
        with process.trace_publishing(said) as span:
            assert span is process.span

    assert traced.spans(SpanName.AGENT_TURN) == []


def test_a_turn_open_as_its_process_is_killed_ends_unfinished_before_it() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    started = TurnStarted(turn_id="t1", agent_id=AGENT.id)
    with (
        pytest.raises(asyncio.CancelledError),
        tracing.process(AGENT, "claude", (), current_span()) as process,
    ):
        with process.trace_publishing(started):
            pass
        raise asyncio.CancelledError

    [process_span] = traced.spans(SpanName.AGENT_PROCESS)
    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert read_attributes(process_span)["orbit.agent.exit_reason"] == "killed"
    assert read_attributes(turn)["orbit.turn.reason"] == "unfinished"
    assert "gen_ai.usage.input_tokens" not in read_attributes(turn)
    assert (turn.end_time or 0) <= (process_span.end_time or 0)


def test_a_turn_finished_in_error_is_a_failed_span() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        with process.trace_publishing(TurnStarted(turn_id="t1", agent_id=AGENT.id)):
            pass
        with process.trace_publishing(
            TurnFinished(turn_id="t1", agent_id=AGENT.id, reason="error")
        ):
            pass

    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert read_attributes(turn)["orbit.turn.reason"] == "error"
    assert "gen_ai.usage.input_tokens" not in read_attributes(turn)
    assert turn.status.status_code is StatusCode.ERROR


def test_a_turn_started_while_another_is_open_ends_that_one_unfinished() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        for turn_id in ("t1", "t2"):
            with process.trace_publishing(TurnStarted(turn_id=turn_id, agent_id=AGENT.id)):
                pass
        with process.trace_publishing(
            TurnFinished(turn_id="t2", agent_id=AGENT.id, reason="completed")
        ):
            pass

    reasons = {
        read_attributes(span)["orbit.turn.id"]: read_attributes(span)["orbit.turn.reason"]
        for span in traced.spans(SpanName.AGENT_TURN)
    }
    assert reasons == {"t1": "unfinished", "t2": "completed"}


def test_a_turn_finished_for_another_turn_leaves_the_open_turn_open() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        with process.trace_publishing(TurnStarted(turn_id="t1", agent_id=AGENT.id)):
            pass
        stray = TurnFinished(turn_id="t0", agent_id=AGENT.id, reason="completed")
        with process.trace_publishing(stray) as span:
            assert span is not process.span

    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert read_attributes(turn)["orbit.turn.reason"] == "unfinished"


def test_without_telemetry_the_current_span_in_a_turn_is_the_turns_no_op_span() -> None:
    tracing = AgentTracing(NoTelemetry())

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        with process.trace_publishing(TurnStarted(turn_id="t1", agent_id=AGENT.id)) as started:
            assert isinstance(started, NoSpan) and started.name == SpanName.AGENT_TURN
            assert started is not process.span
        finished = TurnFinished(turn_id="t1", agent_id=AGENT.id, reason="completed")
        with process.trace_publishing(finished) as ending:
            assert ending is started
        after = AssistantMessage(turn_id="t1", text="done", agent_id=AGENT.id)
        with process.trace_publishing(after) as span:
            assert span is process.span


async def test_without_telemetry_no_event_of_a_run_carries_a_traceparent() -> None:
    session, _ = turns_session(NoTelemetry(), [("t1", "completed")])
    sent = await run_enveloped(session)
    await close(session)

    assert of_turn(sent, "t1") != []
    assert {e.traceparent for e in sent} == {None}


async def test_a_planner_turns_agent_turn_nests_under_its_process() -> None:
    traced = Traced()
    host, _, launcher = session_for(telemetry=traced.telemetry)
    plane = ControlPlane(
        [host], parts=PlaneParts(telemetry=traced.telemetry, habitat=ROOMY_HABITAT)
    )
    launcher.planner_turns = [proposes_two]
    launcher.planner_usages = [USAGE]
    await send(plane, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(plane, idle("planner"))
    await close(plane)

    [process] = traced.spans(SpanName.AGENT_PROCESS)
    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert is_child_of(turn, process)
    assert read_attributes(turn)["orbit.role"] == PLANNER
    assert read_attributes(turn)["orbit.turn.reason"] == "completed"
    assert read_attributes(turn)["gen_ai.usage.input_tokens"] == 10


async def test_a_planner_turn_carries_the_cpu_time_its_container_used_over_it() -> None:
    traced, runtime = Traced(), LocalRuntime()
    host, _, launcher = session_for(telemetry=traced.telemetry, habitat_runtime=runtime)
    plane = ControlPlane(
        [host], parts=PlaneParts(telemetry=traced.telemetry, habitat=ROOMY_HABITAT)
    )

    async def burns(call: Call) -> TurnEndReason:
        runtime.cpu_usage = dict.fromkeys(runtime.containers, BURNED)
        return await proposes_two(call)

    launcher.planner_turns = [burns]
    await send(plane, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(plane, idle("planner"))
    await close(plane)

    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert read_attributes(turn)["orbit.turn.cpu_seconds"] == 1.5


@pytest.mark.parametrize("ending", ["ends", "raises"])
async def test_a_planner_turn_open_as_its_events_end_carries_the_cpu_time_used_up_to_then(
    ending: Ending,
) -> None:
    traced, runtime = Traced(), LocalRuntime()
    launcher = OpenEndedPlanner(FakeHost(), runtime, ending)
    roles = {**ROLES, PLANNER: ROLES[PLANNER].model_copy(update={"runtime": "fake"})}
    host, _, _ = session_for(
        telemetry=traced.telemetry,
        host=launcher.host,
        roles=roles,
        launchers={"fake": launcher},
        habitat_runtime=runtime,
    )
    plane = ControlPlane(
        [host], parts=PlaneParts(telemetry=traced.telemetry, habitat=ROOMY_HABITAT)
    )
    await send(plane, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(plane, idle("planner"))
    await close(plane)

    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert read_attributes(turn)["orbit.turn.reason"] == "unfinished"
    assert read_attributes(turn)["orbit.turn.cpu_seconds"] == 1.5


async def test_a_planner_turn_open_as_it_is_stopped_mid_publish_carries_the_cpu_time_used() -> None:
    traced, stalled, runtime = Traced(), asyncio.Event(), LocalRuntime()
    roles = {**ROLES, PLANNER: ROLES[PLANNER].model_copy(update={"runtime": "fake"})}
    desk, _ = build_desk(
        stall_publishing(stalled),
        telemetry=traced.telemetry,
        roles=roles,
        launchers={"fake": StallingPlanner(FakeHost(), runtime)},
    )
    desk.run_site = RunSite(runtime, addresses=RunAddresses())
    chat = PlannerChat(desk, Tasks(TaskBoard(), ignore_awaited), lambda: ())
    answering = asyncio.create_task(chat.answer("Plan.", Settings()))
    await asyncio.wait_for(stalled.wait(), 5)
    answering.cancel()
    assert await asyncio.wait_for(answering, 5) == "cancelled"
    await eventually(lambda: runtime.started and not runtime.containers)

    [turn] = traced.spans(SpanName.AGENT_TURN)
    assert read_attributes(turn)["orbit.turn.reason"] == "unfinished"
    assert read_attributes(turn)["orbit.turn.cpu_seconds"] == 1.5


async def test_a_planner_turn_started_fresh_after_a_failed_resume_has_its_own_turn_span() -> None:
    traced = Traced()
    finishing: list[str | None] = []

    async def publish(event: Event) -> None:
        if isinstance(event, TurnFinished):
            finishing.append(
                traced.telemetry.carry(EventEnvelope(seq=1, payload=event)).traceparent
            )

    desk, launcher = build_desk(publish, telemetry=traced.telemetry)
    launcher.planner_turns = [loses_resume, chats]
    launcher.planner_usages = [USAGE]

    chat = PlannerChat(desk, Tasks(TaskBoard(), publish), lambda: ())
    chat.restore("saved-1")
    assert await chat.answer("Carry on.", Settings()) == "completed"

    _, fresh = sorted(traced.spans(SpanName.AGENT_PROCESS), key=lambda s: s.start_time or 0)
    [turn] = [span for span in traced.spans(SpanName.AGENT_TURN) if is_child_of(span, fresh)]
    assert read_attributes(turn)["orbit.turn.reason"] == "completed"
    assert {k: read_attributes(turn)[k] for k in USAGE_ATTRIBUTES} == USAGE_ATTRIBUTES
    assert finishing == [traceparent_of(turn)]
