import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from orbit.agent.application.desk import AgentDesk, report_progress
from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.usage import UsageReport
from orbit.protocol import (
    PLANNER_LANE,
    WORK_LANE,
    AddTask,
    AgentExited,
    AgentReply,
    AgentStarted,
    Catalog,
    Event,
    NewSession,
    ReviewStatus,
    RunningAgent,
    RunTasks,
    Settings,
    Snapshot,
    StepState,
    TaskSpec,
    TurnEndReason,
    Usage,
    Welcome,
)
from tests.agent_fakes import (
    CLAUDE_MODELS,
    LIMITS,
    START,
    STEP,
    Call,
    FakeTree,
    Source,
    Steps,
    Ticks,
    claims_done,
    desk_for,
    events_until,
    fetch_usage_unseen,
    greet,
    host_for,
    of_type,
    put_on_board,
    send,
    session_for,
    snapshot_of,
    verified,
)
from tests.connection_helpers import published
from tests.waiting import eventually


def last_of[E](kind: type[E], events: list[Event]) -> E:
    return [e for e in events if isinstance(e, kind)][-1]


TASKS = (TaskSpec(prompt="Add a flag."), TaskSpec(prompt="Document it."))

STARTED_AT = datetime(2026, 12, 30, 9, 15, tzinfo=UTC)


async def opening(session: WorkspaceHost, count: int) -> list[Event]:
    await greet(session)
    return await published(session, count)


async def test_welcome_is_followed_by_a_snapshot_of_the_open_session() -> None:
    session, _, _ = session_for(verification=verified(Steps()))
    put_on_board(session, *TASKS)
    welcome, catalog, snapshot = await opening(session, 3)
    await session.close()

    assert isinstance(welcome, Welcome)
    assert isinstance(catalog, Catalog)
    assert isinstance(snapshot, Snapshot)
    assert [t.task for t in snapshot.tasks] == list(TASKS)
    assert snapshot.steps == (StepState(name=STEP.name),)
    assert snapshot.steps_title == ""
    assert snapshot.busy == {
        WORK_LANE: False,
        PLANNER_LANE: False,
        "experimenter": False,
        "review": False,
        "habitat": False,
        "scenario": False,
    }
    assert snapshot.session == session.saved_session.summary(snapshot.tasks, Usage(), None)
    assert (snapshot.settings, snapshot.model_choices) == (Settings(), ())
    assert (snapshot.review, snapshot.agents) == (None, ())


async def test_a_session_without_verification_or_agents_snapshots_none() -> None:
    session = host_for(settings=Settings(model="opus"))
    *_, snapshot = await opening(session, 3)
    await session.close()

    assert isinstance(snapshot, Snapshot)
    assert (snapshot.steps, snapshot.agents) == ((), ())
    assert (snapshot.settings, snapshot.model_choices, snapshot.model_ids) == (
        Settings(model="opus"),
        (),
        {},
    )


async def test_the_snapshot_offers_the_planners_runtimes_models_with_their_ids() -> None:
    models = replace(CLAUDE_MODELS, aliases={**CLAUDE_MODELS.aliases, "fast": "claude-haiku-5-5"})
    session, _, _ = session_for(models={CLAUDE: models})
    *_, snapshot = await opening(session, 3)
    await session.close()

    assert isinstance(snapshot, Snapshot)
    assert snapshot.model_choices == ("fable", "opus", "sonnet", "haiku", "fast")
    assert snapshot.model_ids == {**CLAUDE_MODELS.aliases, "fast": "claude-haiku-5-5"}


async def test_with_reviews_on_the_snapshot_has_the_review_status() -> None:
    session, _, _ = session_for(tree=FakeTree(), review=True)
    *_, snapshot = await opening(session, 3)
    await session.close()

    assert isinstance(snapshot, Snapshot)
    assert snapshot.review == ReviewStatus(paused=False, open_batches=0)


async def test_usage_fetched_before_attaching_comes_after_the_snapshot() -> None:
    session, _, _ = session_for(usage=Source(UsageReport(LIMITS)))
    await fetch_usage_unseen(session)
    events = await opening(session, 4)
    await session.close()

    kinds = [type(e).__name__ for e in events]
    assert kinds == ["Welcome", "Catalog", "Snapshot", "UsageChanged"]


async def test_with_no_usage_fetched_the_catalog_is_followed_by_the_snapshot() -> None:
    session, _, _ = session_for(usage=Source(UsageReport(LIMITS)))
    events = await opening(session, 3)
    await session.close()

    assert [type(e).__name__ for e in events] == ["Welcome", "Catalog", "Snapshot"]


async def test_an_unanswered_call_is_an_open_request_of_its_agent_until_replied_to() -> None:
    steps = Steps(True)
    steps.gate = asyncio.Event()
    session, _, _ = session_for(claims_done, verification=verified(steps), tree=FakeTree())
    await send(session, AddTask(task=TASKS[0]))
    await send(session, RunTasks())
    await eventually(lambda: steps.runs == [STEP.name])
    [waiting] = (await snapshot_of(session)).agents
    [request] = waiting.open_requests
    steps.gate.set()
    await events_until(
        session, lambda e: isinstance(e, AgentReply) and e.request_id == request.request_id
    )
    agents = (await snapshot_of(session)).agents
    await session.close()

    assert (waiting.agent_id, waiting.role, waiting.task_id) == ("agent-1", "coder", "1")
    assert request.tool == "complete_task"
    assert all(not agent.open_requests for agent in agents)


async def test_a_frontend_attaching_sees_its_running_agents_last_note_and_start() -> None:
    reported = asyncio.Event()
    going_on = asyncio.Event()

    async def reports(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("report_progress", note="writing the tests")
        reported.set()
        await going_on.wait()
        return await claims_done(call)

    clock = Ticks()
    session, _, _ = session_for(reports, verification=verified(Steps()), clock=clock)
    await send(session, AddTask(task=TASKS[0]))
    await send(session, RunTasks())
    await eventually(reported.is_set)
    read_before = clock.reads
    snapshot = await snapshot_of(session)
    going_on.set()
    await session.close()

    [running] = snapshot.agents
    assert running.note == "writing the tests"
    assert running.started_at is not None
    assert START <= running.started_at < START + timedelta(minutes=read_before)


async def test_a_new_session_is_snapshot_empty_after_the_switch() -> None:
    session, _, _ = session_for()
    await send(session, AddTask(task=TASKS[0]))
    await send(session, NewSession(name="other"))
    await events_until(session, of_type(Snapshot))
    events = await events_until(session, of_type(Snapshot))
    await session.close()

    snapshot = last_of(Snapshot, events)
    assert snapshot.tasks == ()
    assert snapshot.session.name == "other" and snapshot.session.current


class Seen:
    def __init__(self) -> None:
        self.desk: AgentDesk | None = None
        self.running: list[tuple[str, tuple[RunningAgent, ...]]] = []

    async def publish(self, event: Event) -> None:
        assert self.desk is not None
        self.running.append((type(event).__name__, self.desk.running))

    def at(self, kind: str) -> tuple[RunningAgent, ...]:
        return [running for name, running in self.running if name == kind][-1]


class Answers:
    def __init__(self, desk: AgentDesk) -> None:
        self.desk = desk
        self.running: tuple[RunningAgent, ...] = ()

    async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply:
        self.running = self.desk.running
        return Reply("ok")


def watched_desk(clock: Clock | None = None) -> tuple[AgentDesk, Seen]:
    seen = Seen()
    seen.desk = desk_for(seen.publish, clock=clock)
    return seen.desk, seen


async def test_an_agent_is_running_only_once_its_start_is_published() -> None:
    desk, _ = watched_desk(lambda: STARTED_AT)
    agent = desk.open(Answers(desk), "coder", "1")
    before = desk.running
    await desk.publish(AgentStarted(agent_id=agent.id, role="coder", task_id="1"))

    assert before == ()
    assert desk.running == (
        RunningAgent(agent_id=agent.id, role="coder", task_id="1", started_at=STARTED_AT),
    )


async def test_a_running_agent_starts_at_the_time_its_start_was_published() -> None:
    clock = Ticks()
    desk, _ = watched_desk(clock)
    agent = desk.open(Answers(desk), "coder", "1")
    await desk.publish(AgentStarted(agent_id=agent.id, role="coder", task_id="1"))
    clock()

    [running] = desk.running
    assert running.started_at == START


async def test_a_running_agent_has_no_note_before_it_reports_progress() -> None:
    desk, _ = watched_desk()
    agent = desk.open(Answers(desk), "coder", "1")
    await desk.publish(AgentStarted(agent_id=agent.id, role="coder", task_id="1"))

    [running] = desk.running
    assert running.note is None


async def test_a_running_agent_carries_the_note_it_reported_last() -> None:
    desk, _ = watched_desk()
    agent = desk.open(Answers(desk), "coder", "1")
    await desk.publish(AgentStarted(agent_id=agent.id, role="coder", task_id="1"))
    for note in ("reading", "tests"):
        await report_progress(desk.publish, agent.id, "1", {"note": note})

    [running] = desk.running
    assert running.note == "tests"


async def test_a_note_reported_before_the_start_is_published_is_not_kept() -> None:
    desk, _ = watched_desk()
    agent = desk.open(Answers(desk), "coder", "1")
    await report_progress(desk.publish, agent.id, "1", {"note": "early"})
    await desk.publish(AgentStarted(agent_id=agent.id, role="coder", task_id="1"))

    [running] = desk.running
    assert running.note is None


async def test_a_new_agent_of_the_same_task_starts_without_the_exited_agents_note() -> None:
    desk, _ = watched_desk()
    first = desk.open(Answers(desk), "coder", "1")
    await desk.publish(AgentStarted(agent_id=first.id, role="coder", task_id="1"))
    await report_progress(desk.publish, first.id, "1", {"note": "tests"})
    await desk.publish(AgentExited(agent_id=first.id, reason="finished"))
    desk.close(first)
    second = desk.open(Answers(desk), "coder", "1")
    await desk.publish(AgentStarted(agent_id=second.id, role="coder", task_id="1"))

    [running] = desk.running
    assert (running.agent_id, running.note) == (second.id, None)


async def test_an_exited_agent_started_again_under_its_id_has_neither_note_nor_old_start() -> None:
    clock = Ticks()
    desk, _ = watched_desk(clock)
    agent = desk.open(Answers(desk), "coder", "1")
    await desk.publish(AgentStarted(agent_id=agent.id, role="coder", task_id="1"))
    await report_progress(desk.publish, agent.id, "1", {"note": "tests"})
    await desk.publish(AgentExited(agent_id=agent.id, reason="finished"))
    await desk.publish(AgentStarted(agent_id=agent.id, role="coder", task_id="1"))

    [running] = desk.running
    assert (running.note, running.started_at) == (None, START + timedelta(minutes=1))


async def test_a_closed_agent_keeps_no_note_or_start() -> None:
    desk, _ = watched_desk()
    agent = desk.open(Answers(desk), "coder", "1")
    await desk.publish(AgentStarted(agent_id=agent.id, role="coder", task_id="1"))
    await report_progress(desk.publish, agent.id, "1", {"note": "tests"})
    desk.close(agent)

    assert (desk._notes, desk._announced) == ({}, {})


async def test_an_agent_is_not_running_once_its_exit_is_published() -> None:
    desk, seen = watched_desk()
    agent = desk.open(Answers(desk), "coder", "1")
    await desk.publish(AgentStarted(agent_id=agent.id, role="coder", task_id="1"))
    await desk.publish(AgentExited(agent_id=agent.id, reason="finished"))

    assert seen.at("AgentExited") == ()
    assert desk.running == ()


async def test_a_closed_agent_is_not_running() -> None:
    desk, _ = watched_desk()
    agent = desk.open(Answers(desk), "coder", "1")
    await desk.publish(AgentStarted(agent_id=agent.id, role="coder", task_id="1"))
    desk.close(agent)

    assert desk.running == ()


async def test_a_call_is_an_open_request_only_once_its_request_is_published() -> None:
    desk, seen = watched_desk()
    run = Answers(desk)
    agent = desk.open(run, "coder", "1")
    await desk.publish(AgentStarted(agent_id=agent.id, role="coder", task_id="1"))
    await desk.handle("token-1", "get_task", {})

    [requesting] = seen.at("AgentRequest")
    [answering] = run.running
    [replying] = seen.at("AgentReply")
    assert requesting.open_requests == replying.open_requests == ()
    assert [request.tool for request in answering.open_requests] == ["get_task"]
