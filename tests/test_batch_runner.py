import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.application.batch_frontend import UNANSWERED
from orbit.agent.application.batches import RETRY_WAIT
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.domain.batches import (
    DEPTH_CHANGED,
    NOT_REPOSITORY,
    NOT_SERVED,
    OWNED,
    RESUMED,
    SESSION_BUSY,
    SWITCHED,
    word_outcome,
)
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.sessions import SessionRecord
from orbit.agent.domain.workspaces import PathKind, word_not_repository
from orbit.protocol import (
    PLANNER,
    ActivateSession,
    AddWorkspace,
    Attach,
    AutoEnded,
    BatchChanged,
    BatchFinished,
    BusyChanged,
    CommandAccepted,
    DeleteBatch,
    Event,
    NewSession,
    OwnershipOffered,
    OwnershipTaken,
    PlannerDepthChanged,
    SendMessage,
    Session,
    SetPlannerDepth,
    StopBatch,
    TakeOwnership,
    TurnEndReason,
)
from orbit.protocol.batches import BatchSpec, BatchSummary, RepoProgress
from orbit.tracing import SpanName
from tests.agent_fakes import HELLO, Call, FakeLock, attach_to, host_for, of_type
from tests.batch_fakes import (
    STAGES,
    FakeBatchStore,
    GatedBatchStore,
    HeldFailureStore,
    progress,
    summary,
)
from tests.batch_runner_fakes import AgentSource, EndedSpans, Running, batch_host
from tests.connection_helpers import say, taken, until
from tests.loop_quiet import quiet_within
from tests.plane_fakes import FakeSource, payloads, welcomed
from tests.telemetry_helpers import Traced
from tests.waiting import eventually_awaited, pause_for

WHEN = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)


def spec(*repos: str, parallel: int = 4, stages: int = 2) -> BatchSpec:
    return BatchSpec(name="bug-sweep", repos=repos, parallel=parallel, stages=STAGES[:stages])


def repo(batch: BatchSummary, entry: str) -> RepoProgress:
    return next(progress for progress in batch.repos if progress.repo == entry)


def states(batch: BatchSummary) -> list[str]:
    return [progress.state for progress in batch.repos]


def message(index: int) -> str:
    stage = STAGES[index]
    return f"{stage.goal}\n\nDefinition of done: {stage.done}"


async def test_at_most_parallel_repositories_start_and_the_next_starts_once_one_is_done() -> None:
    running = Running(AgentSource())
    await running.begin()
    await running.start(spec("/src/one", "/src/two", "/src/three", parallel=2, stages=1))

    first = await running.until(lambda batch: states(batch) == ["running", "running", "queued"])
    await running.end_auto("one")
    after = await running.until(lambda batch: repo(batch, "/src/three").state == "running")
    await running.close()

    assert states(first) == ["running", "running", "queued"]
    assert states(after) == ["done", "running", "running"]
    assert "three" not in running.source.opened[:2]


async def test_a_repository_not_served_is_added_and_one_served_already_is_not() -> None:
    served, _ = batch_host("two")
    running = Running(AgentSource(), hosts=(served,))
    await running.begin()
    await running.start(spec("/src/one", "/src/two"))

    batch = await running.until(lambda batch: states(batch) == ["running", "running"])
    await running.close()

    assert [(each.workspace_id, each.added) for each in batch.repos] == [
        ("one", True),
        ("two", False),
    ]
    assert running.source.opened == ["/src/one"]


async def test_the_batch_session_is_named_set_to_auto_and_its_planner_given_the_stage() -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))

    await running.until(lambda batch: batch.repos[0].state == "running")
    entry = await running.entry("one")
    snapshot = await running.snapshot("one")
    await asyncio.wait_for(_launched(source, "one"), 5)
    await running.close()

    assert snapshot.session.name == "batch: bug-sweep"
    assert snapshot.planner_depth == "auto"
    assert [session.name for session in entry.sessions if session.active] == ["batch: bug-sweep"]
    launch = source.launchers["one"].launches[0]
    assert message(0) in launch.prompt
    assert launch.session_id == snapshot.session.id


async def _launched(source: AgentSource, workspace_id: str, count: int = 1) -> None:
    while len(source.launchers[workspace_id].launches) < count:
        await pause_for(0.01, why="polls the launcher, which tells no one")


async def test_a_workspace_with_the_batch_session_saved_reopens_it() -> None:
    saved = SessionRecord(id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN)
    host, _ = batch_host("one", saved=(saved,))
    running = Running(AgentSource(), hosts=(host,))
    await running.begin()

    await running.start(spec("/src/one"))
    await running.until(lambda batch: batch.repos[0].state == "running")
    entry = await running.entry("one")
    await running.close()

    names = [session.name for session in entry.sessions]
    assert names.count("batch: bug-sweep") == 1
    assert [session.id for session in entry.sessions if session.active] == ["saved"]


async def test_a_busy_open_session_has_the_repository_wait_until_it_is_idle() -> None:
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

    await running.start(spec("/src/one"))
    waiting = await running.until(lambda batch: batch.repos[0].state == "waiting")
    gate.set()
    started = await running.until(lambda batch: batch.repos[0].state == "running")
    await user.close()
    await running.close()

    assert waiting.repos[0].reason == SESSION_BUSY
    assert started.repos[0].reason == ""


async def test_a_session_going_idle_while_the_repository_is_served_lets_it_run() -> None:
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
    await eventually_awaited(lambda: _busy(host))
    held = running.hold_after(AddWorkspace)

    await running.start(spec("/src/one"))
    await asyncio.wait_for(held.sent.wait(), 5)
    await quiet_within(0.5)
    gate.set()
    await quiet_within(0.5)
    held.release.set()
    started = await running.until(lambda batch: batch.repos[0].state == "running")
    await user.close()
    await running.close()

    assert started.repos[0].reason == ""


async def test_a_repository_waiting_for_another_orbit_runs_once_this_one_takes_over() -> None:
    lock = FakeLock()
    host, _ = batch_host("one", owner=WorkspaceOwner(pid=42), lock=lock)
    running = Running(AgentSource(), hosts=(host,))
    await running.begin()
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host))
    await running.start(spec("/src/one"))
    waiting = await running.until(lambda batch: batch.repos[0].state == "waiting")

    lock.free = True
    await asyncio.wait_for(_offered(user), 5)
    await say(user, "take", TakeOwnership(take=True))
    started = await running.until(lambda batch: batch.repos[0].state == "running")
    await user.close()
    await running.close()

    assert waiting.repos[0].reason == OWNED
    assert started.repos[0].reason == ""


async def _busy(host: WorkspaceHost) -> bool:
    entry = await host.entry()
    return any(session.active and session.state == "running" for session in entry.sessions)


async def _offered(connection: Session) -> None:
    async for envelope in connection.events():
        if isinstance(envelope.payload, OwnershipOffered):
            return


async def test_a_workspace_another_orbit_owns_has_the_repository_wait() -> None:
    host, _ = batch_host("one", owner=WorkspaceOwner(pid=42))
    running = Running(AgentSource(), hosts=(host,))
    await running.begin()
    await running.start(spec("/src/one", "/src/two"))

    batch = await running.until(lambda batch: states(batch) == ["waiting", "running"])
    await running.close()

    assert batch.repos[0].reason == OWNED


async def test_a_stage_done_gives_the_planner_the_next_and_the_last_done_makes_it_done() -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))

    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)
    await running.end_auto("one", phases=3)
    second = await running.until(lambda batch: batch.repos[0].stage == 1)
    await asyncio.wait_for(_launched(source, "one", 2), 5)
    await running.end_auto("one", phases=2)
    done = await running.until(lambda batch: batch.state == "finished")
    await running.close()

    assert (second.repos[0].state, second.repos[0].phase) == ("running", 0)
    assert message(1) in source.launchers["one"].launches[1].prompt
    assert (done.repos[0].state, done.repos[0].stage, done.repos[0].phase) == ("done", 1, 2)


async def test_a_stuck_repository_frees_its_place_and_goes_first_once_its_stage_is_done() -> None:
    running = Running(AgentSource())
    await running.begin()
    await running.start(spec("/src/one", "/src/two", "/src/three", parallel=1))

    await running.until(lambda batch: states(batch) == ["running", "queued", "queued"])
    await running.end_auto("one", "nothing_landed", phases=2)
    stuck = await running.until(lambda batch: repo(batch, "/src/two").state == "running")
    await running.end_auto("one")
    picked = await running.until(lambda batch: repo(batch, "/src/one").state == "queued")
    await running.end_auto("two", "planned_nothing")
    moved = await running.until(lambda batch: repo(batch, "/src/one").state == "running")
    await running.close()

    assert (repo(stuck, "/src/one").state, repo(stuck, "/src/one").reason) == (
        "stuck",
        "a phase landed nothing",
    )
    assert repo(picked, "/src/one").stage == 1
    assert states(moved) == ["running", "stuck", "queued"]
    assert repo(moved, "/src/two").reason == "the planner planned nothing more"


async def test_auto_ending_in_another_session_moves_nothing_and_the_batch_session_picks_it_up() -> (
    None
):
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)
    batch_session = (await running.snapshot("one")).session.id
    user = await _switched(running, NewSession(name="today"))
    await running.until(lambda batch: batch.repos[0].state == "stuck")

    await running.end_auto("one")
    await quiet_within(0.5)
    kept = running.store.kept["bug-sweep"].repos[0]
    await say(user, "back", ActivateSession(session=batch_session))
    await eventually_awaited(lambda: _open_is(running, batch_session))
    await running.end_auto("one")
    moved = await running.until(
        lambda batch: batch.repos[0].stage == 1 and batch.repos[0].state == "running"
    )
    await user.close()
    await running.close()

    assert (kept.state, kept.stage, kept.reason) == ("stuck", 0, SWITCHED)
    assert moved.repos[0].reason == ""


async def test_a_stuck_repository_stays_stuck_when_another_session_of_its_workspace_is_done() -> (
    None
):
    running = Running(AgentSource())
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await running.end_auto("one", "nothing_landed")
    await running.until(lambda batch: batch.repos[0].state == "stuck")
    user = await _switched(running, NewSession(name="today"))

    await running.end_auto("one")
    await quiet_within(0.5)
    kept = running.store.kept["bug-sweep"]
    await user.close()
    await running.close()

    assert (kept.repos[0].state, kept.repos[0].stage) == ("stuck", 0)


async def _switched(running: Running, switch: NewSession) -> Session:
    host = running.host("one")
    await eventually_awaited(lambda: _idle(host))
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host))
    await say(user, "switch", switch)
    await eventually_awaited(lambda: _open_named(host, switch.name))
    return user


async def _idle(host: WorkspaceHost) -> bool:
    return not await _busy(host)


async def _open_named(host: WorkspaceHost, name: str | None) -> bool:
    entry = await host.entry()
    return any(session.active and session.name == name for session in entry.sessions)


async def _open_is(running: Running, session_id: str) -> bool:
    entry = await running.host("one").entry()
    return any(session.active and session.id == session_id for session in entry.sessions)


async def test_a_finished_batch_runs_again_once_a_stuck_repository_is_picked_up() -> None:
    running = Running(AgentSource())
    await running.begin()
    await running.start(spec("/src/one"))

    await running.until(lambda batch: batch.repos[0].state == "running")
    await running.end_auto("one", "phase_cap")
    finished = await running.until(lambda batch: batch.state == "finished")
    await running.end_auto("one")
    again = await running.until(lambda batch: batch.repos[0].state == "running")
    await running.close()

    assert finished.repos[0].state == "stuck"
    assert (again.state, again.repos[0].stage) == ("running", 1)


async def test_a_batch_finishing_running_again_and_finishing_again_is_told_finished_twice() -> None:
    running = Running(AgentSource())
    await running.begin()
    await running.start(spec("/src/one"))

    await running.until(lambda batch: batch.repos[0].state == "running")
    await running.end_auto("one", "phase_cap")
    await running.until(lambda batch: batch.state == "finished")
    await eventually_awaited(lambda: _idle(running.host("one")))
    await running.end_auto("one")
    await running.until(lambda batch: batch.repos[0].state == "running")
    await running.end_auto("one")
    await running.until(lambda batch: batch.state == "finished")
    finished = running.hear_finished()
    await running.close()

    assert finished == [
        BatchFinished(name="bug-sweep", done=0, stuck=1, failed=0),
        BatchFinished(name="bug-sweep", done=1, stuck=0, failed=0),
    ]


async def test_a_failed_clone_a_missing_path_and_a_plain_directory_fail_and_the_others_run() -> (
    None
):
    source = AgentSource()
    source.clone_fails = "Couldn't clone https://example.com/bad.git: not found"
    source.kinds["/src/gone"] = PathKind.MISSING
    source.facts["/src/plain"] = PathFacts(kind="not_repository", resolved="/src/plain")
    running = Running(source)
    await running.begin()
    entries = ("https://example.com/bad.git", "/src/gone", "/src/plain", "/src/one")
    await running.start(spec(*entries))

    batch = await running.until(lambda batch: states(batch) == [*["failed"] * 3, "running"])
    await running.close()

    assert [(each.state, each.reason) for each in batch.repos[:3]] == [
        ("failed", "Couldn't clone https://example.com/bad.git: not found"),
        ("failed", "Can't add /src/gone: there's nothing there."),
        ("failed", NOT_REPOSITORY),
    ]
    assert batch.repos[2].added


async def test_a_plain_directory_the_source_refuses_to_serve_fails_with_the_refusal() -> None:
    source = AgentSource()
    source.unavailable = word_not_repository("/src/plain")
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/plain"))

    batch = await running.until(lambda batch: batch.state == "finished")
    await running.close()

    [repo] = batch.repos
    assert (repo.state, repo.added, repo.workspace_id) == ("failed", False, None)
    assert repo.reason == (
        "Can't add /src/plain: /src/plain isn't a git repository, and Orbit runs agents only in"
        " git repositories; run git init there."
    )


async def test_a_repository_cloned_is_added_and_runs() -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("https://example.com/three.git"))

    cloning = await running.until(lambda batch: batch.repos[0].state == "cloning")
    batch = await running.until(lambda batch: batch.repos[0].state == "running")
    await running.close()

    assert cloning.repos[0].workspace_id is None
    assert (batch.repos[0].workspace_id, batch.repos[0].added) == ("three.git", True)


async def test_every_change_is_saved_and_told_until_the_batch_is_finished() -> None:
    source = AgentSource()
    source.kinds["/src/gone"] = PathKind.MISSING
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one", "/src/two", "/src/gone", stages=1))

    await running.until(lambda batch: states(batch) == ["running", "running", "failed"])
    await running.end_auto("one")
    await running.end_auto("two", "nothing_landed")
    finished = await running.until(lambda batch: batch.state == "finished")
    await running.close()

    assert states(finished) == ["done", "stuck", "failed"]
    assert running.store.kept["bug-sweep"] == finished
    assert len(running.seen) == len({batch.model_dump_json() for batch in running.seen})


async def test_the_last_repository_settling_tells_every_connection_once_the_batch_finished() -> (
    None
):
    source = AgentSource()
    source.kinds["/src/gone"] = PathKind.MISSING
    running = Running(source)
    await running.begin()
    other = await welcomed(running.plane)
    await running.start(spec("/src/one", "/src/two", "/src/gone", stages=1))

    await running.until(lambda batch: states(batch) == ["running", "running", "failed"])
    await running.end_auto("one")
    await running.until(lambda batch: states(batch) == ["done", "running", "failed"])
    in_flight = running.hear_finished()
    await running.end_auto("two", "nothing_landed")
    await running.until(lambda batch: batch.state == "finished")
    finished = running.hear_finished()
    heard = payloads(taken(other))
    told = [event for event in heard if isinstance(event, BatchFinished)]
    await running.close()

    assert in_flight == []
    assert finished == [BatchFinished(name="bug-sweep", done=1, stuck=1, failed=1)]
    assert told == finished
    assert heard.index(told[0]) > _find_finished_change(heard)


def _find_finished_change(events: list[Event]) -> int:
    return next(
        index
        for index, event in enumerate(events)
        if isinstance(event, BatchChanged)
        and event.batch.name == "bug-sweep"
        and event.batch.state == "finished"
    )


async def test_a_batch_finished_as_it_starts_is_told_finished_once() -> None:
    nightly = summary("nightly", progress("/src/one")).model_copy(update={"state": "stopped"})
    running = Running(AgentSource(), FakeBatchStore(nightly))
    await running.begin()
    await running.start(spec("/src/one"))

    await running.until(lambda batch: batch.state == "finished")
    await quiet_within(1)
    finished = running.hear_finished()
    await running.close()

    assert finished == [BatchFinished(name="bug-sweep", done=0, stuck=0, failed=1)]


async def test_a_finished_batch_whose_stuck_repository_ends_stuck_again_is_told_finished_once() -> (
    None
):
    running = Running(AgentSource())
    await running.begin()
    await running.start(spec("/src/one"))

    await running.until(lambda batch: batch.repos[0].state == "running")
    await running.end_auto("one", "phase_cap")
    first = await running.until(lambda batch: batch.state == "finished")
    await running.end_auto("one", "nothing_landed", phases=2)
    again = await running.until(lambda batch: batch.repos[0].reason != first.repos[0].reason)
    await quiet_within(0.5)
    finished = running.hear_finished()
    await running.close()

    assert (again.state, again.repos[0].state) == ("finished", "stuck")
    assert again.repos[0] != first.repos[0]
    assert finished == [BatchFinished(name="bug-sweep", done=0, stuck=1, failed=0)]


async def test_a_finished_batch_kept_again_after_a_restart_is_not_told_finished_again() -> None:
    stuck = progress("/src/one", "stuck", word_outcome("phase_cap"))
    batch = summary("bug-sweep", stuck.model_copy(update={"workspace_id": "one"}))
    kept = batch.model_copy(update={"state": "finished"})
    saved = SessionRecord(id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN)
    host, _ = batch_host("one", saved=(saved,))
    running = Running(AgentSource(), FakeBatchStore(kept), hosts=(host,))
    await running.begin()
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host))
    await say(user, "back", ActivateSession(session="saved"))

    await running.end_auto("one", "nothing_landed", phases=2)
    again = await running.until(lambda batch: batch.repos[0].reason != stuck.reason)
    await quiet_within(0.5)
    finished = running.hear_finished()
    await user.close()
    await running.close()

    assert (again.state, again.repos[0].state) == ("finished", "stuck")
    assert running.store.kept["bug-sweep"] == again
    assert finished == []


async def test_a_host_refusing_the_stage_has_the_repository_stuck_saying_why() -> None:
    host = host_for(workspace="/src/one", workspace_id="one", roles={})
    running = Running(FakeSource(), hosts=(host,))
    await running.begin()
    await running.start(spec("/src/one"))

    batch = await running.until(lambda batch: batch.repos[0].state == "stuck")
    await running.close()

    assert batch.repos[0].reason == "Planning needs a planner role."
    assert batch.state == "finished"


async def test_a_batch_session_that_cannot_be_reopened_has_the_repository_stuck() -> None:
    saved = SessionRecord(id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN)
    host, _ = batch_host("one", saved=(saved,), elsewhere=frozenset({"saved"}))
    running = Running(AgentSource(), hosts=(host,))
    await running.begin()
    await running.start(spec("/src/one"))

    batch = await running.until(lambda batch: batch.repos[0].state == "stuck")
    await running.close()

    assert batch.repos[0].reason == "Can't open \"batch: bug-sweep\": it's open in another orbit."


async def test_a_store_failing_as_a_repository_starts_is_logged_and_it_starts_on_retry(
    caplog: pytest.LogCaptureFixture,
) -> None:
    running = Running(AgentSource())
    await running.begin()
    await running.start(spec("/src/one"))
    running.store.save_fails = "disk I/O error"
    await asyncio.wait_for(_logged(caplog, "Couldn't start a batch's repository"), 5)

    running.store.save_fails = None
    await running.sleeps.wake()
    batch = await running.until(lambda batch: batch.repos[0].state == "running")
    await running.close()

    assert batch.repos[0].workspace_id == "one"
    assert running.sleeps.slept == [RETRY_WAIT]


async def test_a_store_failing_as_a_stage_ends_is_logged_and_the_next_end_moves_it_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one", stages=1))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)

    running.store.save_fails = "disk I/O error"
    await running.end_auto("one")
    await asyncio.wait_for(_logged(caplog, "Couldn't move the batches on"), 5)
    running.store.save_fails = None
    await running.end_auto("one")
    batch = await running.until(lambda batch: batch.state == "finished")
    await running.close()

    assert batch.repos[0].state == "done"


async def test_a_store_failing_as_a_stage_ends_moves_it_on_once_something_more_is_heard(
    caplog: pytest.LogCaptureFixture,
) -> None:
    traced = Traced()
    source = AgentSource()
    running = Running(source, telemetry=traced.telemetry)
    await running.begin()
    await running.start(spec("/src/one", stages=1))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)

    running.store.save_fails = "disk I/O error"
    await running.end_auto("one")
    await asyncio.wait_for(_logged(caplog, "Couldn't move the batches on"), 5)
    running.store.save_fails = None
    await running.start(spec("/src/two").model_copy(update={"name": "nightly"}))
    batch = await running.until(lambda batch: batch.state == "finished")
    await running.close()

    assert batch.repos[0].state == "done"
    outcomes = [
        (span.attributes or {}).get("orbit.batch.outcome")
        for span in traced.spans(SpanName.BATCH_STAGE)
    ]
    assert outcomes[0] == "done"


async def test_a_connection_ending_once_the_stage_is_set_has_it_stuck_and_frees_its_place() -> None:
    traced = Traced()
    running = Running(AgentSource(), telemetry=traced.telemetry)
    await running.begin()
    running.cut_after(SetPlannerDepth)
    await running.start(spec("/src/one", "/src/two", parallel=1))

    batch = await running.until(lambda batch: repo(batch, "/src/two").state == "running")
    await running.close()

    assert (repo(batch, "/src/one").state, repo(batch, "/src/one").reason) == (
        "stuck",
        UNANSWERED,
    )
    first = traced.spans(SpanName.BATCH_STAGE)[0]
    assert dict(first.attributes or {}) == {
        "orbit.batch.name": "bug-sweep",
        "orbit.workspace.id": "one",
        "orbit.batch.stage": 0,
        "orbit.batch.outcome": "failed",
    }


async def test_a_connection_ending_while_cloning_has_it_fail_and_frees_its_place() -> None:
    running = Running(AgentSource())
    await running.begin()
    running.cut_after(AddWorkspace)
    await running.start(spec("https://example.com/three.git", "/src/two", parallel=1))

    batch = await running.until(lambda batch: repo(batch, "/src/two").state == "running")
    await running.close()

    cloned = repo(batch, "https://example.com/three.git")
    assert (cloned.state, cloned.reason) == ("failed", UNANSWERED)


async def test_a_connection_ending_once_a_clone_is_served_starts_it_again_in_its_workspace() -> (
    None
):
    source = AgentSource()
    running = Running(source)
    await running.begin()
    running.cut_after(Attach)
    await running.start(spec("https://example.com/three.git"))

    batch = await running.until(lambda batch: batch.repos[0].state == "running")
    await running.close()

    assert source.cloning == ["https://example.com/three.git"]
    assert batch.repos[0].workspace_id in source.launchers
    assert batch.repos[0].added


async def test_a_store_failing_as_a_failed_start_frees_its_place_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = AgentSource()
    source.clone_gate = asyncio.Event()
    running = Running(source)
    await running.begin()
    await running.start(spec("https://example.com/three.git"))
    await running.until(lambda batch: batch.repos[0].state == "cloning")

    running.store.save_fails = "disk I/O error"
    source.clone_gate.set()
    await asyncio.wait_for(_logged(caplog, "Couldn't free a batch's repository"), 5)
    await running.close()

    assert running.store.kept["bug-sweep"].repos[0].state == "cloning"


async def test_a_store_failing_to_free_a_failed_start_frees_it_once_saves_work_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = AgentSource()
    source.clone_gate = asyncio.Event()
    running = Running(source)
    await running.begin()
    await running.start(spec("https://example.com/three.git", "/src/two", parallel=1))
    await running.until(lambda batch: batch.repos[0].state == "cloning")

    running.store.save_fails = "disk I/O error"
    source.clone_gate.set()
    await asyncio.wait_for(_logged(caplog, "Couldn't free a batch's repository"), 5)
    running.store.save_fails = None
    await running.sleeps.wake()
    batch = await running.until(lambda batch: repo(batch, "/src/two").state == "running")
    await running.close()

    cloned = repo(batch, "https://example.com/three.git")
    assert (cloned.state, cloned.reason) == ("failed", "disk I/O error")
    assert running.sleeps.slept[0] == RETRY_WAIT


async def test_a_store_failing_to_free_a_failed_start_again_tries_once_more_later(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = AgentSource()
    source.clone_gate = asyncio.Event()
    running = Running(source)
    await running.begin()
    await running.start(spec("https://example.com/three.git", parallel=1))
    await running.until(lambda batch: batch.repos[0].state == "cloning")

    running.store.save_fails = "disk I/O error"
    source.clone_gate.set()
    await asyncio.wait_for(_logged(caplog, "Couldn't free a batch's repository"), 5)
    caplog.clear()
    await running.sleeps.wake()
    await asyncio.wait_for(_logged(caplog, "Couldn't free a batch's repository"), 5)
    running.store.save_fails = None
    await running.sleeps.wake()
    batch = await running.until(lambda batch: batch.state == "finished")
    await running.close()

    assert batch.repos[0].state == "failed"


async def test_a_store_failing_as_the_last_stage_ends_finishes_the_batch_once_saves_work(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one", stages=1))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)

    running.store.save_fails = "disk I/O error"
    await running.end_auto("one")
    await asyncio.wait_for(_logged(caplog, "Couldn't move the batches on"), 5)
    running.store.save_fails = None
    await running.sleeps.wake()
    batch = await running.until(lambda batch: batch.state == "finished")
    await running.close()

    assert batch.repos[0].state == "done"


async def test_a_store_failing_as_a_batch_session_leaves_auto_makes_it_stuck_once_saves_work(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one", stages=1))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)

    running.store.save_fails = "disk I/O error"
    await running.host("one").outbox.put(PlannerDepthChanged(in_effect="behaviour"))
    await asyncio.wait_for(_logged(caplog, "Couldn't move the batches on"), 5)
    running.store.save_fails = None
    await running.sleeps.wake()
    batch = await running.until(lambda batch: batch.state == "finished")
    await running.close()

    assert (batch.repos[0].state, batch.repos[0].reason) == ("stuck", DEPTH_CHANGED)


async def test_a_stuck_repository_shows_running_while_its_session_works() -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one", stages=1))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)
    outbox = running.host("one").outbox
    await outbox.put(AutoEnded(outcome="nothing_landed", phases=1, summary=""))
    stuck = await running.until(lambda batch: batch.state == "finished")

    await outbox.put(BusyChanged(busy=True))
    working = await running.until(lambda batch: batch.repos[0].state == "running")
    await outbox.put(BusyChanged(busy=False))
    ended = await running.until(lambda batch: batch.repos[0].state == "stuck")
    await running.close()

    assert working.state == "running"
    assert ended == stuck


async def test_a_store_failing_as_the_runner_starts_carries_the_batches_on_once_saves_work(
    caplog: pytest.LogCaptureFixture,
) -> None:
    saved = SessionRecord(id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN)
    host, launcher = batch_host("one", saved=(saved,))
    carried = progress("/src/one", "running").model_copy(update={"workspace_id": "one"})
    store = FakeBatchStore(summary("bug-sweep", progress("/src/two", "cloning"), carried))
    store.save_fails = "disk I/O error"
    running = Running(AgentSource(), store, hosts=(host,))

    await running.begin()
    await asyncio.wait_for(_logged(caplog, "Couldn't carry the batches on"), 5)
    store.save_fails = None
    await running.sleeps.wake()
    batch = await running.until(lambda batch: states(batch) == ["running", "running"])
    await quiet_within(0.5)
    await running.close()

    assert batch.repos[0].workspace_id == "two"
    assert len(launcher.launches) == 1
    assert RESUMED in launcher.launches[0].prompt


async def test_a_stuck_repositorys_session_ending_before_the_runner_recovers_moves_it_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    saved = SessionRecord(id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN)
    host, _ = batch_host("one", saved=(saved,))
    stuck = progress("/src/one", "stuck", DEPTH_CHANGED).model_copy(update={"workspace_id": "one"})
    store = FakeBatchStore(summary("bug-sweep", progress("/src/two", "cloning"), stuck))
    store.save_fails = "disk I/O error"
    running = Running(AgentSource(), store, hosts=(host,))

    await running.begin()
    await asyncio.wait_for(_logged(caplog, "Couldn't carry the batches on"), 5)
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host, saved.id))
    await running.end_auto("one")
    await until(user, of_type(AutoEnded))
    store.save_fails = None
    await running.sleeps.wake()
    batch = await running.until(lambda batch: batch.repos[1].stage == 1)
    await user.close()
    await running.close()

    assert batch.repos[1].state != "stuck"


async def test_a_store_failing_as_a_waiting_repositorys_workspace_frees_starts_it_on_retry(
    caplog: pytest.LogCaptureFixture,
) -> None:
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
    await running.start(spec("/src/one"))
    await running.until(lambda batch: batch.repos[0].state == "waiting")

    running.store.save_fails = "disk I/O error"
    gate.set()
    await asyncio.wait_for(_logged(caplog, "Couldn't free a batch's repository"), 5)
    running.store.save_fails = None
    await running.sleeps.wake()
    started = await running.until(lambda batch: batch.repos[0].state == "running")
    await user.close()
    await running.close()

    assert started.repos[0].reason == ""


async def test_a_waiting_repository_started_again_before_its_unsaved_free_is_retried_runs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    host, launcher = batch_host("one")
    gate = asyncio.Event()

    async def busy(call: Call) -> TurnEndReason:
        await gate.wait()
        return "completed"

    launcher.planner_turns = [busy, *launcher.planner_turns]
    running = Running(AgentSource(), hosts=(host,))
    saved: list[str] = []

    def note_save(batch: BatchSummary) -> bool:
        saved.append(batch.repos[0].state)
        return batch.repos[0].state in {"running", "queued"}

    running.store.fails_for = note_save
    await running.begin()
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host))
    await say(user, "plan", SendMessage(agent=PLANNER, text="Look around."))
    await running.start(spec("/src/one"))
    await running.until(lambda batch: batch.repos[0].state == "waiting")

    running.store.save_fails = "disk I/O error"
    gate.set()
    await asyncio.wait_for(_logged(caplog, "Couldn't free a batch's repository"), 5)
    running.store.save_fails = None
    restarted = len(saved)
    await host.outbox.put(OwnershipTaken())
    await running.until(lambda batch: batch.repos[0].state == "running")
    await quiet_within(0.5)
    await running.sleeps.wake()
    await quiet_within(0.5)
    await user.close()
    await running.close()

    kept = running.store.kept["bug-sweep"].repos[0]
    assert (kept.state, kept.workspace_id) == ("running", "one")
    assert not {"queued", "stuck"} & set(saved[restarted:])


async def test_a_repository_freed_as_its_failed_start_ends_is_started_by_that_end() -> None:
    host, launcher = batch_host("one")
    turn_gate = asyncio.Event()

    async def busy(call: Call) -> TurnEndReason:
        await turn_gate.wait()
        return "completed"

    launcher.planner_turns = [busy, *launcher.planner_turns]
    store = HeldFailureStore()
    running = Running(AgentSource(), store, hosts=(host,))
    await running.begin()
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(host))
    await say(user, "plan", SendMessage(agent=PLANNER, text="Look around."))
    await running.start(spec("/src/one"))
    await running.until(lambda batch: batch.repos[0].state == "waiting")

    def release() -> None:
        store.save_fails = None
        running.runner.wake()

    store.save_fails = "disk I/O error"
    store.fails_for = lambda batch: batch.repos[0].state == "running"
    store.held = lambda batch: batch.repos[0].state == "queued"
    store.on_release = release
    restarted = len(store.saved)
    turn_gate.set()
    await asyncio.wait_for(store.holding.wait(), 5)
    await host.outbox.put(OwnershipTaken())
    await running.sleeps.wake()
    await quiet_within(0.5)
    in_flight = store.saved[restarted:]
    store.gate.set()
    started = await running.until(lambda batch: batch.repos[0].state == "running")
    await quiet_within(0.5)
    await user.close()
    await running.close()

    assert in_flight == []
    assert (started.repos[0].workspace_id, started.repos[0].reason) == ("one", "")
    assert not {"queued", "stuck"} & set(store.saved[restarted:])


async def _end_unsaved(running: Running, caplog: pytest.LogCaptureFixture, *outcomes: str) -> None:
    running.store.save_fails = "disk I/O error"
    for outcome in outcomes:
        caplog.clear()
        await running.end_auto("one", outcome)
        await asyncio.wait_for(_logged(caplog, "Couldn't move the batches on"), 5)


async def test_auto_endings_kept_while_saves_fail_move_the_repository_on_in_the_order_heard(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = AgentSource()
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)

    await _end_unsaved(running, caplog, "done", "nothing_landed")
    running.store.save_fails = None
    await running.sleeps.wake()
    await running.until(lambda batch: batch.repos[0].state == "stuck")
    await quiet_within(0.5)
    await running.close()

    kept = running.store.kept["bug-sweep"].repos[0]
    assert (kept.state, kept.stage) == ("stuck", 1)


async def test_a_stage_span_ends_with_its_auto_ending_only_once_that_is_saved(
    caplog: pytest.LogCaptureFixture,
) -> None:
    telemetry = EndedSpans()
    source = AgentSource()
    running = Running(source, telemetry=telemetry)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)

    await _end_unsaved(running, caplog, "done")
    unsaved = telemetry.outcomes(SpanName.BATCH_STAGE)
    running.store.save_fails = None
    await running.sleeps.wake()
    await running.until(lambda batch: batch.repos[0].stage == 1)
    await running.close()

    assert unsaved == []
    assert telemetry.outcomes(SpanName.BATCH_STAGE)[0] == "done"


async def test_an_auto_ending_saved_before_a_later_one_fails_is_not_applied_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    telemetry = EndedSpans()
    source = AgentSource()
    running = Running(source, telemetry=telemetry)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)

    await _end_unsaved(running, caplog, "done", "nothing_landed")
    caplog.clear()
    running.store.fails_for = lambda batch: batch.repos[0].state == "stuck"
    await running.sleeps.wake()
    await running.until(lambda batch: batch.repos[0].stage == 1)
    await asyncio.wait_for(_logged(caplog, "Couldn't move the batches on"), 5)
    running.store.save_fails = None
    await running.sleeps.wake()
    batch = await running.until(lambda batch: batch.repos[0].state == "stuck")
    await running.close()

    assert batch.repos[0].stage == 1
    assert telemetry.outcomes(SpanName.BATCH_STAGE) == ["done"]


async def test_a_batch_deleted_while_its_kept_endings_are_saved_leaves_the_runner_running(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = GatedBatchStore()
    store.gate.set()
    source = AgentSource()
    running = Running(source, store)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)
    await running.ask(StopBatch(name="bug-sweep"))
    await _end_unsaved(running, caplog, "done", "nothing_landed")

    caplog.clear()
    store.save_fails = None
    store.gate.clear()
    store.saving.clear()
    await running.sleeps.wake()
    await asyncio.wait_for(store.saving.wait(), 5)
    deleting = asyncio.create_task(running.ask(DeleteBatch(name="bug-sweep")))
    await quiet_within(0.5)
    store.gate.set()
    deleted = await asyncio.wait_for(deleting, 5)
    taken(running.watcher)
    await running.start(spec("/src/two").model_copy(update={"name": "other"}))
    other = await running.until(lambda batch: states(batch) == ["running"], "other")
    await running.close()

    assert isinstance(deleted, CommandAccepted)
    assert "bug-sweep" not in store.kept
    assert states(other) == ["running"]
    assert caplog.messages == []


async def test_a_failure_waiting_to_try_again_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def fail(duration: timedelta) -> None:
        raise RuntimeError("no clock")

    source = AgentSource()
    running = Running(source, sleep=fail)
    await running.begin()
    await running.start(spec("/src/one", stages=1))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)

    running.store.save_fails = "disk I/O error"
    await running.end_auto("one")
    await asyncio.wait_for(_logged(caplog, "Couldn't wait to move the batches on"), 5)
    await running.close()


async def _logged(caplog: pytest.LogCaptureFixture, message: str) -> None:
    while message not in caplog.messages:
        await pause_for(0.01, why="polls the log, which tells no one")


async def test_each_stage_run_is_recorded_in_a_span_with_its_outcome() -> None:
    traced = Traced()
    source = AgentSource()
    running = Running(source, telemetry=traced.telemetry)
    await running.begin()
    await running.start(spec("/src/one"))

    await running.until(lambda batch: batch.repos[0].state == "running")
    await asyncio.wait_for(_launched(source, "one"), 5)
    await running.end_auto("one")
    await running.until(lambda batch: batch.repos[0].stage == 1)
    await asyncio.wait_for(_launched(source, "one", 2), 5)
    await running.end_auto("one", "nothing_landed")
    await running.until(lambda batch: batch.state == "finished")
    await running.close()

    spans = traced.spans(SpanName.BATCH_STAGE)
    assert [dict(span.attributes or {}) for span in spans] == [
        {
            "orbit.batch.name": "bug-sweep",
            "orbit.workspace.id": "one",
            "orbit.batch.stage": stage,
            "orbit.batch.outcome": outcome,
        }
        for stage, outcome in ((0, "done"), (1, "nothing_landed"))
    ]
    assert all(span.parent is None for span in spans)


async def test_a_stage_span_left_running_ends_as_the_plane_closes() -> None:
    traced = Traced()
    source = AgentSource()
    running = Running(source, telemetry=traced.telemetry)
    await running.begin()
    await running.start(spec("/src/one"))
    await running.until(lambda batch: batch.repos[0].state == "running")
    await running.close()

    spans = traced.spans(SpanName.BATCH_STAGE)
    assert len(spans) == 1
    assert "orbit.batch.outcome" not in (spans[0].attributes or {})


async def test_a_path_served_somewhere_the_catalog_doesnt_list_fails() -> None:
    source = AgentSource()
    source.facts["/src/one"] = PathFacts(kind="repository", resolved="/elsewhere/one")
    running = Running(source)
    await running.begin()
    await running.start(spec("/src/one"))

    batch = await running.until(lambda batch: batch.repos[0].state == "failed")
    await running.close()

    assert (batch.repos[0].reason, batch.repos[0].workspace_id) == (NOT_SERVED, None)
