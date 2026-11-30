"""Stopping, resuming and deleting a batch on a control plane, carrying the batches on as it
starts again, and the repositories made stuck as their batch session leaves ``auto`` or their
workspace stops being served."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial

import pytest

from orbit.agent import ControlPlane, WorkspaceHost
from orbit.agent.application.batch_frontend import Frontend
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import PlaneParts
from orbit.agent.domain.autopilot import NO_CARRIED, AutoState, Goal, GoalHold
from orbit.agent.domain.batches import (
    DEPTH_CHANGED,
    LOCAL_BATCHES,
    NOT_SERVED,
    RESUMED,
    SESSION_BUSY,
    STOP_FIRST,
    SWITCHED,
    WORKSPACE_REMOVED,
)
from orbit.agent.domain.sessions import SessionRecord, locked_message
from orbit.agent.domain.workspaces import PathKind
from orbit.protocol import (
    BUSY,
    INVALID,
    PLANNER,
    UNKNOWN,
    ActivateSession,
    AddWorkspace,
    Attach,
    AutoEnded,
    BatchesChanged,
    Catalog,
    Command,
    CommandAccepted,
    CommandRefused,
    DeleteBatch,
    EventEnvelope,
    NewSession,
    RemoveWorkspace,
    ResumeBatch,
    SendMessage,
    SetPlannerDepth,
    StartBatch,
    StopBatch,
    TaskSpec,
    TaskState,
    TurnEndReason,
)
from orbit.protocol.batches import BatchSpec, BatchState, BatchSummary, RepoProgress, RepoState
from orbit.tracing import SpanName
from tests.agent_fakes import (
    HELLO,
    Call,
    FakeStore,
    attach_to,
    claims_done,
    proposes_two,
    store_of,
)
from tests.batch_fakes import STAGES, FakeBatchStore, GatedBatchStore
from tests.batch_runner_fakes import (
    AgentSource,
    EndedFrontend,
    EndedSpans,
    GatedSource,
    Running,
    batch_host,
    launched,
    logged,
    runs_work,
)
from tests.connection_helpers import say, taken
from tests.loop_quiet import quiet_within
from tests.plane_fakes import payloads, welcomed, workspace
from tests.waiting import eventually, eventually_awaited

WHEN = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)
ACCEPTED = CommandAccepted(command_id="ask")


def spec(*repos: str, parallel: int = 4) -> BatchSpec:
    """The batch ``bug-sweep`` over ``repos``, ``parallel`` at once, in :data:`STAGES`."""
    return BatchSpec(name="bug-sweep", repos=repos, parallel=parallel, stages=STAGES)


def kept(*repos: RepoProgress, state: BatchState, name: str = "bug-sweep") -> BatchSummary:
    """The batch ``name`` over ``repos``, in ``state``, as a store kept it."""
    batch_spec = spec(*(repo.repo for repo in repos)).model_copy(update={"name": name})
    return BatchSummary(name=name, spec=batch_spec, state=state, repos=repos)


def repo(
    entry: str,
    state: RepoState = "queued",
    workspace_id: str | None = None,
    reason: str = "",
    added: bool = False,
) -> RepoProgress:
    return RepoProgress(
        repo=entry,
        workspace_id=workspace_id,
        stage=0,
        state=state,
        reason=reason,
        phase=0,
        added=added,
    )


def states(batch: BatchSummary) -> list[str]:
    return [progress.state for progress in batch.repos]


def message(index: int) -> str:
    """What the planner is given for stage ``index`` of :data:`STAGES`."""
    stage = STAGES[index]
    return f"{stage.goal}\n\nDefinition of done: {stage.done}"


def refused(code: str, text: str) -> CommandRefused:
    return CommandRefused(command_id="ask", code=code, message=text)


def arm(host: WorkspaceHost) -> None:
    """Have ``host``'s auto wake-up armed, waiting for a task."""
    host._autopilot.restore(AutoState(Goal(armed=("t1",)), NO_CARRIED))


def armed(host: WorkspaceHost) -> tuple[str, ...]:
    """The tasks ``host``'s auto wake-up waits for."""
    return host._autopilot.state.goal.armed


def held(host: WorkspaceHost) -> GoalHold:
    """Until when ``host``'s auto wake-up arms nothing for the tasks accepted."""
    return host._autopilot.state.goal.hold


async def idle(host: WorkspaceHost) -> bool:
    return not await runs_work(host)


async def running_two_of_five(source: GatedSource) -> Running:
    """A control plane running five repositories, two at once, both planners busy."""
    running = Running(source)
    await running.begin()
    names = ("one", "two", "three", "four", "five")
    await running.start(spec(*(f"/src/{name}" for name in names), parallel=2))
    await running.until(lambda batch: states(batch)[:2] == ["running", "running"])
    for name in ("one", "two"):
        await eventually_awaited(partial(runs_work, running.host(name)))
    return running


async def test_stopping_starts_nothing_more_and_disarms_running_sessions_leaving_their_work() -> (
    None
):
    source = GatedSource()
    running = await running_two_of_five(source)
    for name in ("one", "two"):
        arm(running.host(name))

    outcome = await running.ask(StopBatch(name="bug-sweep"))
    await quiet_within(0.5)
    batch = running.store.kept["bug-sweep"]
    disarmed = [armed(running.host(name)) for name in ("one", "two")]
    busy = [await runs_work(running.host(name)) for name in ("one", "two")]
    source.planned.set()
    await running.close()

    assert outcome == ACCEPTED
    assert batch.state == "stopped"
    assert states(batch) == ["running", "running", "queued", "queued", "queued"]
    assert source.opened == ["/src/one", "/src/two"]
    assert disarmed == [(), ()]
    assert busy == [True, True]


async def test_stopping_now_cancels_the_planner_turns_in_the_running_sessions() -> None:
    source = GatedSource()
    running = await running_two_of_five(source)

    outcome = await running.ask(StopBatch(name="bug-sweep", mode="now"))
    for name in ("one", "two"):
        await eventually_awaited(partial(idle, running.host(name)))
    batch = running.store.kept["bug-sweep"]
    source.planned.set()
    await running.close()

    assert outcome == ACCEPTED
    assert batch.state == "stopped"


async def test_stopping_now_cancels_the_coder_running_in_a_batch_session_and_disarms_it() -> None:
    gate = asyncio.Event()
    cancelled = asyncio.Event()

    async def codes(call: Call) -> TurnEndReason:
        try:
            await gate.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return "completed"

    host, launcher = batch_host("one")
    launcher.planner_turns = [proposes_two, *launcher.planner_turns]
    launcher.scripts = [codes, codes]
    running = Running(AgentSource(), hosts=(host,))
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["running"])
    await eventually(lambda: any(launch.agent.role == "coder" for launch in launcher.launches))
    armed_before = armed(host)

    outcome = await running.ask(StopBatch(name="bug-sweep", mode="now"))
    await asyncio.wait_for(cancelled.wait(), 5)
    shut = not gate.is_set()
    disarmed = (armed(host), held(host))
    await quiet_within(0.5)
    prompts = [launch for launch in launcher.launches if launch.agent.role == PLANNER]
    gate.set()
    await running.close()

    assert outcome == ACCEPTED
    assert armed_before != ()
    assert shut
    assert disarmed == ((), "until_message")
    assert len(prompts) == 1


async def test_a_stage_done_while_stopped_waits_queued_for_the_resume() -> None:
    source = GatedSource()
    source.planned.set()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["running"])
    await running.ask(StopBatch(name="bug-sweep"))

    await running.end_auto("one")
    held = await running.until(lambda batch: batch.repos[0].stage == 1)
    await quiet_within(0.5)
    launches = len(source.launchers["one"].launches)
    await running.ask(ResumeBatch(name="bug-sweep"))
    resumed = await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(source.launchers["one"], launches + 1), 5)
    await running.close()

    assert states(held) == ["queued"]
    assert resumed.repos[0].stage == 1
    assert message(1) in source.launchers["one"].launches[-1].prompt


async def test_a_batch_stopped_while_a_repository_is_added_leaves_it_queued_served() -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    held = running.hold_after(AddWorkspace)
    await running.start(spec("/src/one"))
    await asyncio.wait_for(held.sent.wait(), 5)

    await running.ask(StopBatch(name="bug-sweep"))
    held.release.set()
    batch = await running.until(lambda batch: batch.repos[0].workspace_id == "one")
    await quiet_within(0.5)
    final = running.store.kept["bug-sweep"]
    await running.close()

    assert (batch.state, final.repos[0].state) == ("stopped", "queued")
    assert source.launchers["one"].launches == []


async def test_a_batch_stopped_as_its_session_is_attached_to_sends_no_stage() -> None:
    telemetry = EndedSpans()
    source = AgentSource()
    running = Running(source, telemetry=telemetry)
    await running.begin()
    held = running.hold_after(Attach)
    await running.start(spec("/src/one"))
    await asyncio.wait_for(held.sent.wait(), 5)

    await running.ask(StopBatch(name="bug-sweep"))
    held.release.set()
    await quiet_within(0.5)
    final = running.store.kept["bug-sweep"]
    snapshot = await running.snapshot("one")
    await running.close()

    assert (final.state, states(final)) == ("stopped", ["queued"])
    assert snapshot.planner_depth != "auto"
    assert source.launchers["one"].launches == []
    assert telemetry.outcomes(SpanName.BATCH_STAGE) == ["stopped"]


async def test_a_batch_stopped_as_its_planner_is_set_to_auto_sends_no_stage() -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    held = running.hold_after(SetPlannerDepth)
    await running.start(spec("/src/one"))
    await asyncio.wait_for(held.sent.wait(), 5)

    await running.ask(StopBatch(name="bug-sweep"))
    held.release.set()
    await quiet_within(0.5)
    final = running.store.kept["bug-sweep"]
    await running.close()

    assert (final.state, states(final)) == ("stopped", ["queued"])
    assert source.launchers["one"].launches == []


async def test_a_batch_stopped_as_a_carried_session_is_attached_to_sends_no_carry() -> None:
    host, launcher = batch_host("one")
    store = FakeBatchStore(kept(repo("/src/one", "stuck", "one", SWITCHED), state="stopped"))
    running = Running(AgentSource(), store, hosts=(host,))
    await running.begin()
    held = running.hold_after(Attach)
    await running.ask(ResumeBatch(name="bug-sweep"))
    await asyncio.wait_for(held.sent.wait(), 5)

    await running.ask(StopBatch(name="bug-sweep"))
    held.release.set()
    await quiet_within(0.5)
    final = running.store.kept["bug-sweep"]
    await running.close()

    assert (final.state, states(final)) == ("stopped", ["running"])
    assert launcher.launches == []


async def test_resuming_a_stopped_batch_has_its_running_planners_carry_on() -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(source.launchers["one"]), 5)
    await eventually_awaited(lambda: idle(running.host("one")))
    await running.ask(StopBatch(name="bug-sweep"))

    outcome = await running.ask(ResumeBatch(name="bug-sweep"))
    await asyncio.wait_for(launched(source.launchers["one"], 2), 5)
    batch = running.store.kept["bug-sweep"]
    await running.close()

    assert outcome == ACCEPTED
    assert (batch.state, states(batch)) == ("running", ["running"])
    assert RESUMED in source.launchers["one"].launches[1].prompt


class DraftingSource(GatedSource):
    """A :class:`GatedSource` whose planners' first turns, once ``planned`` is set, propose two
    drafts, and whose coders claim their tasks done."""

    def make(self, name: str) -> WorkspaceHost:
        host = super().make(name)
        launcher = self.launchers[name]
        launcher.planner_turns = [self._draft, *launcher.planner_turns[1:]]
        launcher.scripts = [claims_done] * 4
        return host

    async def _draft(self, call: Call) -> TurnEndReason:
        await self.planned.wait()
        return await proposes_two(call)


def planner_prompts(source: AgentSource, workspace_id: str) -> list[str]:
    """The prompts of the planner turns in ``workspace_id``, in order."""
    launches = source.launchers[workspace_id].launches
    return [launch.prompt for launch in launches if launch.agent.role == PLANNER]


async def landed(running: Running, workspace_id: str, count: int) -> bool:
    """Whether ``count`` tasks have landed in the open session of ``workspace_id``."""
    snapshot = await running.snapshot(workspace_id)
    return [task.status for task in snapshot.tasks] == ["completed"] * count


async def stopped_mid_turn(source: DraftingSource) -> Running:
    """A control plane running a batch over ``one``, stopped as its planner's first turn ran,
    which then proposed two drafts, accepted and landed."""
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(source.launchers["one"]), 5)
    await running.ask(StopBatch(name="bug-sweep", mode="finish"))
    source.planned.set()
    await eventually_awaited(partial(landed, running, "one", 2))
    await eventually_awaited(partial(idle, running.host("one")))
    await quiet_within(0.5)
    return running


async def test_a_batch_stopped_mid_turn_lands_its_drafts_and_wakes_no_planner() -> None:
    source = DraftingSource()
    running = await stopped_mid_turn(source)
    prompts = planner_prompts(source, "one")
    armed_after = armed(running.host("one"))
    await running.close()

    assert len(prompts) == 1
    assert message(0) in prompts[0]
    assert armed_after == ()


async def test_resuming_a_batch_stopped_mid_turn_wakes_its_planner_to_carry_on() -> None:
    source = DraftingSource()
    running = await stopped_mid_turn(source)
    launcher = source.launchers["one"]
    launcher.planner_turns = [proposes_two, *launcher.planner_turns]

    await running.ask(ResumeBatch(name="bug-sweep"))
    await eventually_awaited(partial(landed, running, "one", 4))
    await eventually(lambda: len(planner_prompts(source, "one")) == 3)
    prompts = planner_prompts(source, "one")
    await running.close()

    assert RESUMED in prompts[1]
    assert "has finished." in prompts[2]


async def test_a_store_failing_as_the_runner_carries_the_batches_on_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = FakeBatchStore(kept(repo("/src/one", "waiting", "one", SESSION_BUSY), state="running"))
    store.save_fails = "disk I/O error"
    running = Running(AgentSource(), store)

    await running.begin()
    await asyncio.wait_for(logged(caplog, "Couldn't carry the batches on"), 5)
    await running.close()

    assert states(store.kept["bug-sweep"]) == ["waiting"]


async def test_a_connection_unanswered_as_the_runner_carries_the_batches_on_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = FakeBatchStore(kept(repo("/src/one", "running", "one"), state="stopped"))
    running = Running(AgentSource(), store)
    running.end_next()

    await running.begin()
    await asyncio.wait_for(logged(caplog, "Couldn't carry the batches on"), 5)
    await running.start(spec("/src/two").model_copy(update={"name": "nightly"}))
    batch = await running.until(lambda batch: states(batch) == ["running"], name="nightly")
    await running.close()

    assert batch.state == "running"


def end_recovering_noting_openers(running: Running, until: Callable[[], bool]) -> list[str]:
    """Who opens each connection the batch runner makes from now on, in order: ``recovery``
    for its loop, carrying the batches on, or ``job`` for a repository being started; each the
    loop opens ends before anything is answered, as :class:`EndedFrontend` does, until
    ``until`` holds."""
    runner = running.runner
    connect = runner._connect
    openers: list[str] = []

    def noted() -> Frontend:
        recovering = asyncio.current_task() is runner._loop
        openers.append("recovery" if recovering else "job")
        return EndedFrontend() if recovering and not until() else connect()

    runner._connect = noted
    return openers


async def test_a_connection_unanswered_as_the_runner_carries_the_batches_on_carries_them_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    saved = SessionRecord(id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN)
    host, launcher = batch_host("one", saved=(saved,))
    store = FakeBatchStore(
        kept(repo("/src/one", "running", "one"), state="running"),
        kept(repo("/src/three", "running", "three"), state="stopped", name="stopped"),
    )
    running = Running(AgentSource(), store, hosts=(host,))
    openers = end_recovering_noting_openers(running, lambda: bool(launcher.launches))

    await running.begin()
    await asyncio.wait_for(logged(caplog, "Couldn't carry the batches on"), 5)
    await asyncio.wait_for(launched(launcher), 5)
    await eventually(lambda: not running.runner._jobs)
    await running.start(spec("/src/two").model_copy(update={"name": "nightly"}))
    batch = await running.until(lambda batch: states(batch) == ["running"], name="nightly")
    await quiet_within(0.5)
    await running.close()

    assert len(launcher.launches) == 1
    assert RESUMED in launcher.launches[0].prompt
    assert openers == ["recovery", "job", "job"]
    assert batch.state == "running"


async def test_resuming_tells_running_planners_requeues_failed_and_re_adds_removed() -> None:
    host, launcher = batch_host("one")
    store = FakeBatchStore(
        kept(
            repo("/src/one", "running", "one"),
            repo("/src/two", "failed", reason="Couldn't clone it."),
            repo("/src/three", "stuck", "three", WORKSPACE_REMOVED, added=True),
            state="stopped",
        )
    )
    source = AgentSource()
    running = Running(source, store, hosts=(host,))
    await running.begin()

    outcome = await running.ask(ResumeBatch(name="bug-sweep"))
    batch = await running.until(lambda batch: states(batch) == ["running"] * 3)
    await asyncio.wait_for(launched(launcher), 5)
    await asyncio.wait_for(launched(source.launchers["two"]), 5)
    await asyncio.wait_for(launched(source.launchers["three"]), 5)
    await running.close()

    assert outcome == ACCEPTED
    assert batch.state == "running"
    assert RESUMED in launcher.launches[0].prompt
    assert message(0) in source.launchers["two"].launches[0].prompt
    assert RESUMED in source.launchers["three"].launches[0].prompt
    assert [each.workspace_id for each in batch.repos] == ["one", "two", "three"]
    assert sorted(source.opened) == ["/src/three", "/src/two"]


async def test_a_repository_switched_away_reopens_its_batch_session_once_the_open_one_is_idle() -> (
    None
):
    saved = SessionRecord(id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN)
    host, launcher = batch_host("one", saved=(saved,))
    gate = asyncio.Event()

    async def busy(call: Call) -> TurnEndReason:
        await gate.wait()
        return "completed"

    launcher.planner_turns = [busy, *launcher.planner_turns]
    store = FakeBatchStore(kept(repo("/src/one", "stuck", "one", SWITCHED), state="stopped"))
    running = Running(AgentSource(), store, hosts=(host,))
    await running.begin()
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host))
    await say(user, "today", NewSession(name="today"))
    await say(user, "plan", SendMessage(agent=PLANNER, text="Look around."))
    await eventually_awaited(lambda: runs_work(host))

    await running.ask(ResumeBatch(name="bug-sweep"))
    waiting = await running.until(lambda batch: states(batch) == ["waiting"])
    gate.set()
    batch = await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(launcher, 2), 5)
    entry = await running.entry("one")
    await user.close()
    await running.close()

    assert waiting.repos[0].reason == SESSION_BUSY
    assert batch.repos[0].reason == ""
    assert RESUMED in launcher.launches[1].prompt
    assert [session.id for session in entry.sessions if session.active] == ["saved"]


async def test_a_repository_waiting_as_its_batch_stops_starts_its_stage_once_resumed() -> None:
    host, launcher = batch_host("one")
    gate = asyncio.Event()

    async def busy(call: Call) -> TurnEndReason:
        await gate.wait()
        return "completed"

    launcher.planner_turns = [busy, *launcher.planner_turns]
    running = Running(AgentSource(), hosts=(host,))
    await running.begin()
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host))
    await say(user, "plan", SendMessage(agent=PLANNER, text="Look around."))
    await eventually_awaited(lambda: runs_work(host))
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["waiting"])
    await running.ask(StopBatch(name="bug-sweep"))

    gate.set()
    await eventually_awaited(lambda: idle(host))
    await quiet_within(0.5)
    stopped = running.store.kept["bug-sweep"]
    await running.ask(ResumeBatch(name="bug-sweep"))
    batch = await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(launcher, 2), 5)
    await user.close()
    await running.close()

    assert states(stopped) == ["waiting"]
    assert batch.repos[0].workspace_id == "one"
    assert message(0) in launcher.launches[-1].prompt


async def test_a_clone_carried_on_as_its_batch_stops_is_queued_and_starts_once_resumed() -> None:
    url = "https://example.com/three.git"
    source = AgentSource()
    source.clone_gate = asyncio.Event()
    store = FakeBatchStore(kept(repo(url, "stuck", "gone", WORKSPACE_REMOVED), state="stopped"))
    running = Running(source, store)
    await running.begin()
    await running.ask(ResumeBatch(name="bug-sweep"))
    await running.until(lambda batch: states(batch) == ["cloning"])

    await running.ask(StopBatch(name="bug-sweep"))
    source.clone_gate.set()
    await running.until(lambda batch: batch.repos[0].workspace_id == "three.git")
    await quiet_within(0.5)
    stopped = running.store.kept["bug-sweep"]
    await running.ask(ResumeBatch(name="bug-sweep"))
    batch = await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(source.launchers["three.git"]), 5)
    await running.close()

    assert states(stopped) == ["queued"]
    assert source.cloning == [url]
    assert batch.repos[0].workspace_id == "three.git"
    assert message(0) in source.launchers["three.git"].launches[0].prompt


async def test_resuming_while_a_clone_runs_leaves_it_cloning_and_clones_once() -> None:
    url = "https://example.com/three.git"
    source = AgentSource()
    source.clone_gate = asyncio.Event()
    running = Running(source)
    await running.begin()
    await running.start(spec(url))
    await running.until(lambda batch: states(batch) == ["cloning"])
    await running.ask(StopBatch(name="bug-sweep"))

    await running.ask(ResumeBatch(name="bug-sweep"))
    resumed = running.store.kept["bug-sweep"]
    source.clone_gate.set()
    batch = await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(source.launchers["three.git"]), 5)
    await quiet_within(0.5)
    await running.close()

    assert (resumed.state, states(resumed)) == ("running", ["cloning"])
    assert source.cloning == [url]
    assert batch.repos[0].workspace_id == "three.git"
    assert len(source.launchers["three.git"].launches) == 1


async def test_a_start_ending_while_a_resume_waits_its_turn_has_the_resume_requeue_it() -> None:
    url = "https://example.com/three.git"
    source = AgentSource()
    source.clone_gate = asyncio.Event()
    source.clone_fails = "Couldn't reach example.com."
    store = GatedBatchStore()
    store.gate.set()
    running = Running(source, store)
    await running.begin()
    held = running.hold_close()
    await running.start(spec(url))
    await running.until(lambda batch: states(batch) == ["cloning"])
    await running.ask(StopBatch(name="bug-sweep"))
    source.clone_gate.set()
    await asyncio.wait_for(held.closing.wait(), 5)
    store.gate.clear()
    store.saving.clear()

    update = asyncio.create_task(running.ask(StartBatch(spec=spec(url))))
    await asyncio.wait_for(store.saving.wait(), 5)
    resume = asyncio.create_task(running.ask(ResumeBatch(name="bug-sweep")))
    await quiet_within(0.5)
    source.clone_fails = None
    held.release.set()
    await eventually(lambda: not running.runner.list_starting("bug-sweep"))
    store.gate.set()
    _, resumed = await asyncio.wait_for(asyncio.gather(update, resume), 5)
    batch = await running.until(lambda batch: states(batch) == ["running"])
    await running.close()

    assert resumed == ACCEPTED
    assert source.cloning == [url, url]
    assert batch.repos[0].workspace_id == "three.git"


async def test_a_served_repository_carried_on_as_its_batch_stops_stays_running() -> None:
    host, launcher = batch_host("one")
    store = FakeBatchStore(kept(repo("/src/one", "stuck", "one", SWITCHED), state="stopped"))
    running = Running(AgentSource(), store, hosts=(host,))
    await running.begin()

    await running.ask(ResumeBatch(name="bug-sweep"))
    await running.ask(StopBatch(name="bug-sweep"))
    await quiet_within(0.5)
    batch = running.store.kept["bug-sweep"]
    await running.close()

    assert (batch.state, states(batch)) == ("stopped", ["running"])
    assert launcher.launches == []


async def test_a_resumed_repository_whose_workspace_isnt_served_is_stuck() -> None:
    store = FakeBatchStore(kept(repo("/src/one", "stuck", "gone", SWITCHED), state="stopped"))
    running = Running(AgentSource(), store)
    await running.begin()

    await running.ask(ResumeBatch(name="bug-sweep"))
    batch = await running.until(lambda batch: states(batch) == ["stuck"])
    await running.close()

    assert batch.repos[0].reason == NOT_SERVED


async def test_stopping_a_stopped_batch_and_resuming_a_running_one_change_nothing() -> None:
    stopped = kept(repo("/src/one"), state="stopped")
    finished = kept(repo("/src/two", "done"), state="running", name="nightly")
    store = FakeBatchStore(stopped, finished)
    running = Running(AgentSource(), store)
    await running.begin()

    outcomes = [
        await running.ask(StopBatch(name="bug-sweep")),
        await running.ask(ResumeBatch(name="nightly")),
    ]
    await quiet_within(0.5)
    await running.close()

    assert outcomes == [ACCEPTED, ACCEPTED]
    assert store.kept == {"bug-sweep": stopped, "nightly": finished}
    assert running.seen == []


@pytest.mark.parametrize(
    "command",
    [StopBatch(name="nope"), ResumeBatch(name="nope"), DeleteBatch(name="nope")],
)
async def test_a_name_no_batch_has_is_refused_as_unknown(command: Command) -> None:
    running = Running(AgentSource())
    await running.begin()
    outcome = await running.ask(command)
    await running.close()
    assert outcome == refused(UNKNOWN, "No batch named nope.")


@pytest.mark.parametrize(
    "command",
    [StopBatch(name="bug-sweep"), ResumeBatch(name="bug-sweep"), DeleteBatch(name="bug-sweep")],
)
async def test_a_local_orbit_refuses_stopping_resuming_and_deleting(command: Command) -> None:
    plane = ControlPlane([workspace("a")], parts=PlaneParts(batches=FakeBatchStore()))
    connection = await welcomed(plane)
    await say(connection, "ask", command)
    outcome = payloads(taken(connection))
    await plane.close()
    assert outcome == [refused(INVALID, LOCAL_BATCHES)]


async def test_a_batch_session_leaving_auto_makes_its_repository_stuck_till_its_stage_is_done() -> (
    None
):
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(source.launchers["one"]), 5)
    host = running.host("one")
    await eventually_awaited(lambda: idle(host))
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host))

    await say(user, "depth", SetPlannerDepth(depth="behaviour"))
    stuck = await running.until(lambda batch: states(batch) == ["stuck"])
    await say(user, "again", SetPlannerDepth(depth="technical"))
    await quiet_within(0.5)
    still = running.store.kept["bug-sweep"].repos[0]
    await say(user, "auto", SetPlannerDepth(depth="auto"))
    await running.end_auto("one")
    moved = await running.until(
        lambda batch: batch.repos[0].stage == 1 and states(batch) == ["running"]
    )
    await user.close()
    await running.close()

    assert stuck.repos[0].reason == DEPTH_CHANGED
    assert (still.state, still.reason) == ("stuck", DEPTH_CHANGED)
    assert moved.repos[0].reason == ""


async def test_removing_a_running_repositorys_workspace_makes_it_stuck() -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(source.launchers["one"]), 5)
    await eventually_awaited(lambda: idle(running.host("one")))
    await quiet_within(0.5)

    outcome = await running.ask(RemoveWorkspace(workspace="one"))
    batch = await running.until(lambda batch: states(batch) == ["stuck"])
    await running.close()

    assert outcome == ACCEPTED
    assert batch.repos[0].reason == WORKSPACE_REMOVED


async def test_activating_another_session_makes_a_running_repository_stuck() -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(source.launchers["one"]), 5)
    host = running.host("one")
    await eventually_awaited(lambda: idle(host))
    batch_session = (await running.snapshot("one")).session.id
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host))

    await say(user, "today", NewSession(name="today"))
    batch = await running.until(lambda batch: states(batch) == ["stuck"])
    await say(user, "back", ActivateSession(session=batch_session))
    await quiet_within(0.5)
    still = running.store.kept["bug-sweep"].repos[0]
    await user.close()
    await running.close()

    assert batch.repos[0].reason == SWITCHED
    assert still.state == "stuck"


async def test_a_restart_carries_on_running_batches_and_leaves_stopped_ones() -> None:
    saved = SessionRecord(id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN)
    host, launcher = batch_host("one", saved=(saved,))
    store = FakeBatchStore(
        kept(
            repo("/src/one", "running", "one"),
            repo("/src/two"),
            repo("/src/three", "waiting", "three", SESSION_BUSY),
            state="running",
        ),
        kept(repo("/src/four"), state="stopped", name="nightly"),
    )
    source = AgentSource()
    running = Running(source, store, hosts=(host,))

    await running.begin()
    await asyncio.wait_for(launched(launcher), 5)
    await eventually_awaited(lambda: _has_launched(source, "two", "three"))
    await quiet_within(0.5)
    batch, nightly = store.kept["bug-sweep"], store.kept["nightly"]
    await running.close()

    assert (batch.state, states(batch)) == ("running", ["running"] * 3)
    assert RESUMED in launcher.launches[0].prompt
    assert launcher.launches[0].session_id == "saved"
    assert message(0) in source.launchers["two"].launches[0].prompt
    assert message(0) in source.launchers["three"].launches[0].prompt
    assert nightly == kept(repo("/src/four"), state="stopped", name="nightly")
    assert "/src/four" not in source.opened


async def _has_launched(source: AgentSource, *names: str) -> bool:
    """Whether the planner of each workspace ``names`` has been launched."""
    return all(name in source.launchers and source.launchers[name].launches for name in names)


async def test_a_restart_runs_the_tasks_a_running_repositorys_batch_session_has_to_run() -> None:
    pending = TaskState(id="t1", task=TaskSpec(prompt="Fix the bug."))
    saved = SessionRecord(
        id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN, tasks=(pending,)
    )
    host, launcher = batch_host("one", saved=(saved,))

    async def coded(call: Call) -> TurnEndReason:
        return "completed"

    launcher.scripts = [coded]
    store = FakeBatchStore(kept(repo("/src/one", "running", "one"), state="running"))
    running = Running(AgentSource(), store, hosts=(host,))

    await running.begin()
    await asyncio.wait_for(launched(launcher), 5)
    await running.close()

    assert launcher.launches[0].agent.role == "coder"


async def test_a_restarted_running_repository_that_cant_be_added_fails() -> None:
    source = AgentSource()
    source.kinds["/src/gone"] = PathKind.MISSING
    store = FakeBatchStore(kept(repo("/src/gone", "running"), state="running"))
    running = Running(source, store)

    await running.begin()
    batch = await running.until(lambda batch: states(batch) == ["failed"])
    await running.close()

    assert batch.repos[0].reason == "Can't add /src/gone: there's nothing there."


async def restarted_over(*kept_batches: BatchSummary) -> tuple[Running, SessionConnection]:
    """A control plane started again over ``kept_batches``, serving ``one``, which keeps the
    batch session ``saved`` of ``bug-sweep``, and a user's connection that has made it the open
    session there."""
    saved = SessionRecord(id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN)
    host, _ = batch_host("one", saved=(saved,))
    running = Running(AgentSource(), FakeBatchStore(*kept_batches), hosts=(host,))
    await running.begin()
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host))
    await say(user, "back", ActivateSession(session="saved"))
    return running, user


async def test_a_stuck_repositorys_stage_done_after_a_restart_moves_it_on_till_the_batch_ends() -> (
    None
):
    running, user = await restarted_over(
        kept(repo("/src/one", "stuck", "one", DEPTH_CHANGED), state="running")
    )

    await running.end_auto("one")
    moved = await running.until(
        lambda batch: batch.repos[0].stage == 1 and states(batch) == ["running"]
    )
    await running.end_auto("one")
    finished = await running.until(lambda batch: batch.state == "finished")
    await user.close()
    await running.close()

    assert moved.repos[0].reason == ""
    assert states(finished) == ["done"]


async def test_a_stopped_batchs_running_repository_done_after_a_restart_queues_its_next_stage() -> (
    None
):
    running, user = await restarted_over(kept(repo("/src/one", "running", "one"), state="stopped"))

    await running.end_auto("one")
    batch = await running.until(lambda batch: batch.repos[0].stage == 1)
    await user.close()
    await running.close()

    assert (batch.state, states(batch)) == ("stopped", ["queued"])


async def test_a_stage_done_in_another_session_after_a_restart_moves_nothing() -> None:
    stuck = kept(repo("/src/one", "stuck", "one", DEPTH_CHANGED), state="running")
    running, user = await restarted_over(stuck)
    await say(user, "today", NewSession(name="today"))

    await running.end_auto("one")
    await quiet_within(0.5)
    batch = running.store.kept["bug-sweep"]
    await user.close()
    await running.close()

    assert batch == stuck


async def test_deleting_a_running_batch_is_refused_until_it_is_stopped() -> None:
    running = Running(AgentSource())
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["running"])

    outcome = await running.ask(DeleteBatch(name="bug-sweep"))
    await running.close()

    assert outcome == refused(BUSY, STOP_FIRST)
    assert "bug-sweep" in running.store.kept


async def test_deleting_a_stopped_batch_forgets_it_and_stops_serving_what_it_added() -> None:
    served, _ = batch_host("two")
    source = GatedSource(gated={"three"})
    running = Running(source, hosts=(served,))
    await running.begin()
    await running.start(spec("/src/one", "/src/two", "/src/three"))
    await running.until(lambda batch: states(batch) == ["running"] * 3)
    await eventually_awaited(lambda: runs_work(running.host("three")))
    await eventually_awaited(lambda: idle(running.host("one")))
    await running.ask(StopBatch(name="bug-sweep"))
    await quiet_within(0.5)

    outcome = await running.ask(DeleteBatch(name="bug-sweep"))
    batches = await greeted_batches(running)
    workspaces = sorted(host.workspace_id for host in running.plane.hosts)
    source.planned.set()
    await running.close()

    assert outcome == ACCEPTED
    assert batches == ()
    assert "bug-sweep" not in running.store.kept
    assert workspaces == ["three", "two"]


async def test_deleting_a_batch_tells_every_connection_the_batches_left_before_accepting() -> None:
    store = FakeBatchStore(kept(repo("/src/one", "failed", reason="gone"), state="finished"))
    running = Running(AgentSource(), store)
    await running.begin()
    connection = await welcomed(running.plane)

    await say(connection, "ask", DeleteBatch(name="bug-sweep"))
    told = [
        event
        for event in payloads(taken(connection))
        if isinstance(event, BatchesChanged | CommandAccepted)
    ]
    await connection.close()
    await running.close()

    assert told == [BatchesChanged(batches=()), ACCEPTED]


async def test_deleting_a_stopped_batch_ends_its_running_repositorys_stage_as_deleted() -> None:
    telemetry = EndedSpans()
    source = AgentSource()
    running = Running(source, telemetry=telemetry)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(source.launchers["one"]), 5)
    await eventually_awaited(lambda: idle(running.host("one")))
    await running.ask(StopBatch(name="bug-sweep"))

    outcome = await running.ask(DeleteBatch(name="bug-sweep"))
    outcomes = telemetry.outcomes(SpanName.BATCH_STAGE)
    await running.close()

    assert outcome == ACCEPTED
    assert outcomes == ["deleted"]


async def test_a_batch_started_again_after_a_delete_isnt_moved_by_the_old_batch_session() -> None:
    saved = SessionRecord(id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN)
    host, launcher = batch_host("one", saved=(saved,))
    running = Running(AgentSource(), hosts=(host,))
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: states(batch) == ["running"])
    await asyncio.wait_for(launched(launcher), 5)
    await eventually_awaited(lambda: idle(host))
    await running.ask(StopBatch(name="bug-sweep"))
    await running.ask(DeleteBatch(name="bug-sweep"))
    taken(running.watcher)  # The batches as they were, then none left.
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host))
    await say(user, "today", NewSession(name="today"))
    store = store_of(host)
    assert isinstance(store, FakeStore)
    store.elsewhere.add("saved")  # So the new batch can't open it, and is stuck unattached.
    await running.start(spec("/src/one"))
    started = await running.until(lambda batch: states(batch) == ["stuck"])

    ended = AutoEnded(outcome="done", phases=1, summary="")
    running.runner.observe(
        "one", EventEnvelope(seq=1, workspace="one", session="saved", payload=ended)
    )
    await quiet_within(0.5)
    batch = running.store.kept["bug-sweep"]
    await user.close()
    await running.close()

    assert (started.repos[0].stage, started.repos[0].reason) == (0, locked_message(saved.name))
    assert (batch.repos[0].stage, states(batch)) == (0, ["stuck"])


async def greeted_batches(running: Running) -> tuple[BatchSummary, ...]:
    """The batches the Catalog lists that greets a new connection to ``running``'s plane."""
    connection = running.plane.connect()
    await say(connection, "hello", HELLO)
    catalog = payloads(taken(connection))[-1]
    await connection.close()
    assert isinstance(catalog, Catalog)
    return catalog.batches


async def test_deleting_a_batch_that_added_nothing_only_forgets_it() -> None:
    store = FakeBatchStore(kept(repo("/src/one", "failed", reason="gone"), state="finished"))
    running = Running(AgentSource(), store)
    await running.begin()

    outcome = await running.ask(DeleteBatch(name="bug-sweep"))
    await running.close()

    assert outcome == ACCEPTED
    assert store.kept == {}


async def test_holding_auto_in_a_session_that_isnt_open_leaves_its_wake_up_armed() -> None:
    host, _ = batch_host("one")
    running = Running(AgentSource(), hosts=(host,))
    await running.begin()
    arm(host)

    await host.hold_auto("another")
    kept = armed(host)
    await host.hold_auto(host.saved_session.id)
    await running.close()

    assert kept == ("t1",)
    assert armed(host) == ()


async def test_holding_auto_in_a_workspace_no_longer_served_does_nothing() -> None:
    running = Running(AgentSource())
    runner = running.plane._runner
    assert runner is not None
    await runner._hosts.hold_auto("gone", "s1")
    await running.close()
