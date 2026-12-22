"""Handing a batch's stage results to its hub on a control plane: each stage with a handoff that
ends ``done`` adds a task to the hub's ``batch: <name>`` session and runs it, waiting while the
hub is busy, held while the batch is stopped, and counted landed or failed as it ends."""

import asyncio
from datetime import UTC, datetime

import pytest

from orbit.agent.api import WorkspaceHost
from orbit.agent.application.ports import Merge
from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.domain.sessions import SessionRecord
from orbit.protocol import (
    AUTO_PHASE_CAP,
    PLANNER,
    AddWorkspace,
    CommandAccepted,
    DeleteBatch,
    ResumeBatch,
    SendMessage,
    Session,
    StopBatch,
    TaskMerged,
    TurnEndReason,
)
from orbit.protocol.batches import BatchSpec, BatchSummary, HandoffCounts
from tests.agent_fakes import (
    HELLO,
    Call,
    FakeTree,
    ScriptedLauncher,
    attach_to,
    claims_done,
    gives_up,
    hangs,
)
from tests.batch_fakes import STAGES, FakeBatchStore, progress
from tests.batch_runner_fakes import (
    AgentSource,
    HeldFrontend,
    Running,
    batch_host,
    coderless_host,
    launched,
    logged,
    runs_work,
)
from tests.connection_helpers import say
from tests.loop_quiet import quiet_within
from tests.waiting import eventually_awaited

HANDOFF = "Add {repo} at {path}: {summary}"
WHEN = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)


def hub_spec(*repos: str, handoffs: tuple[str | None, ...] = (HANDOFF, None)) -> BatchSpec:
    """The batch ``bug-sweep`` over ``repos`` with the hub ``/src/hub``, in as many of
    :data:`STAGES` as ``handoffs`` has, each handing off as it says."""
    stages = tuple(
        stage.model_copy(update={"handoff": handoff})
        for stage, handoff in zip(STAGES, handoffs, strict=False)
    )
    return BatchSpec(name="bug-sweep", repos=repos, hub="/src/hub", stages=stages)


async def started(running: Running, source: AgentSource, *workspaces: str) -> None:
    """Wait until each repository of ``workspaces`` runs its stage, its planner launched."""
    await running.until(lambda batch: all(repo.state == "running" for repo in batch.repos))
    for workspace_id in workspaces:
        await asyncio.wait_for(launched(source.launchers[workspace_id]), 5)


async def test_a_stage_ending_done_hands_its_filled_handoff_to_the_hub_and_runs_it() -> None:
    hub, hub_launcher = batch_host("hub")
    hub_launcher.scripts = [claims_done]
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    await running.start(hub_spec("/src/one"))
    await started(running, source, "one")

    await running.end_auto("one", summary="Fixed two bugs.")
    batch = await running.until(lambda batch: batch.handoffs.landed == 1)
    snapshot = await running.snapshot("hub")
    await running.close()

    prompt = "Add /src/one at /src/one: Fixed two bugs."
    assert snapshot.session.name == "batch: bug-sweep"
    assert [(task.task.prompt, task.task.role) for task in snapshot.tasks] == [(prompt, "coder")]
    assert [launch.agent.role for launch in hub_launcher.launches] == ["coder"]
    assert batch.handoffs == HandoffCounts(landed=1)
    assert (batch.repos[0].stage, batch.repos[0].state) == (1, "running")


async def test_a_cloned_repository_hands_off_its_served_path_and_its_url_as_the_repo() -> None:
    hub, hub_launcher = batch_host("hub")
    hub_launcher.scripts = [claims_done]
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    await running.start(hub_spec("https://example.com/three.git"))
    await started(running, source, "three.git")

    await running.end_auto("three.git", summary="Fixed a bug.")
    await running.until(lambda batch: batch.handoffs.landed == 1)
    snapshot = await running.snapshot("hub")
    await running.close()

    # The clone is served as the workspace ``three.git``, which the fake hosts at /src/three.git.
    prompt = "Add https://example.com/three.git at /src/three.git: Fixed a bug."
    assert [task.task.prompt for task in snapshot.tasks] == [prompt]


async def test_a_stage_without_a_handoff_or_not_done_hands_nothing_off() -> None:
    hub, hub_launcher = batch_host("hub")
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    await running.start(hub_spec("/src/one", handoffs=(None, HANDOFF)))
    await started(running, source, "one")

    await running.end_auto("one")
    await running.until(lambda batch: batch.repos[0].stage == 1)
    await running.end_auto("one", outcome=AUTO_PHASE_CAP)
    batch = await running.until(lambda batch: batch.repos[0].state == "stuck")
    await quiet_within(0.5)
    snapshot = await running.snapshot("hub")
    await running.close()

    assert batch.handoffs == HandoffCounts()
    assert batch.handoff_queue == ()
    assert snapshot.session.name == "batch: bug-sweep"
    assert snapshot.tasks == ()
    assert hub_launcher.launches == []


async def test_handoffs_wait_while_the_hub_is_busy_and_are_added_in_order_once_idle() -> None:
    hub, hub_launcher = batch_host("hub")
    gate = asyncio.Event()

    async def busy(call: Call) -> TurnEndReason:
        await gate.wait()
        return "completed"

    hub_launcher.planner_turns = [busy, *hub_launcher.planner_turns]
    hub_launcher.scripts = [claims_done, claims_done]
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(hub))
    await say(user, "plan", SendMessage(agent=PLANNER, text="Look around."))
    await eventually_awaited(lambda: runs_work(hub))
    await running.start(hub_spec("/src/one", "/src/two", handoffs=(HANDOFF,)))
    await started(running, source, "one", "two")

    await running.end_auto("one", summary="first")
    await running.end_auto("two", summary="second")
    queued = await running.until(lambda batch: batch.handoffs.queued == 2)
    gate.set()
    landed = await running.until(lambda batch: batch.handoffs.landed == 2)
    snapshot = await running.snapshot("hub")
    await user.close()
    await running.close()

    assert queued.handoff_queue == (
        "Add /src/one at /src/one: first",
        "Add /src/two at /src/two: second",
    )
    assert queued.state == "finished"
    assert tuple(task.task.prompt for task in snapshot.tasks) == queued.handoff_queue
    assert landed.handoffs == HandoffCounts(landed=2)


async def test_a_batch_waiting_on_a_hub_another_batch_runs_in_is_freed_once_it_goes_idle() -> None:
    hub, hub_launcher = batch_host("hub")
    gate = asyncio.Event()

    async def held(call: Call) -> TurnEndReason:
        await gate.wait()
        return await claims_done(call)

    hub_launcher.scripts = [held, claims_done]
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    await running.start(hub_spec("/src/one", handoffs=(HANDOFF,)))
    await started(running, source, "one")
    await running.end_auto("one", summary="first")
    await asyncio.wait_for(launched(hub_launcher), 5)
    other = hub_spec("/src/two", handoffs=(HANDOFF,)).model_copy(update={"name": "other"})
    await running.start(other)
    await running.until(lambda batch: batch.repos[0].state == "running", "other")
    await asyncio.wait_for(launched(source.launchers["two"]), 5)

    await running.end_auto("two", summary="second")
    waiting = await running.until(lambda batch: batch.handoffs.queued == 1, "other")
    await quiet_within(0.5)
    gate.set()
    landed = await running.until(lambda batch: batch.handoffs.landed == 1, "other")
    await running.close()

    assert waiting.handoff_queue == ("Add /src/two at /src/two: second",)
    assert landed.handoffs == HandoffCounts(landed=1)


def busy_until(launcher: ScriptedLauncher, gate: asyncio.Event) -> None:
    """Have the first planner turn ``launcher`` runs wait for ``gate``."""

    async def busy(call: Call) -> TurnEndReason:
        await gate.wait()
        return "completed"

    launcher.planner_turns = [busy, *launcher.planner_turns]


async def hold_opening(
    running: Running, source: AgentSource, hub: WorkspaceHost
) -> tuple[Session, HeldFrontend]:
    """A user's connection, attached to ``hub`` while its open session runs work, and the
    connection the batch ``bug-sweep``'s hub job makes, held once its ``AddWorkspace`` is sent,
    the batch started over ``/src/one`` meanwhile and its repository running."""
    user = running.plane.connect()
    await say(user, "hello", HELLO)
    await say(user, "attach", attach_to(hub))
    await say(user, "plan", SendMessage(agent=PLANNER, text="Look around."))
    await eventually_awaited(lambda: runs_work(hub))
    held = running.hold_hub_after(AddWorkspace)
    await running.start(hub_spec("/src/one"))
    await asyncio.wait_for(held.sent.wait(), 5)
    await started(running, source, "one")
    return user, held


async def test_a_hub_going_idle_while_its_session_is_being_opened_takes_the_handoff() -> None:
    hub, hub_launcher = batch_host("hub")
    gate = asyncio.Event()
    busy_until(hub_launcher, gate)
    hub_launcher.scripts = [claims_done]
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    user, held = await hold_opening(running, source, hub)
    await running.end_auto("one", summary="first")
    await running.until(lambda batch: batch.handoffs.queued == 1)

    gate.set()
    await quiet_within(0.5)
    held.release.set()
    landed = await running.until(lambda batch: batch.handoffs.landed == 1)
    await user.close()
    await running.close()

    assert landed.handoffs == HandoffCounts(landed=1)


async def test_a_batch_deleted_while_its_hub_is_being_opened_leaves_a_new_one_free_to_open_it() -> (
    None
):
    hub, hub_launcher = batch_host("hub")
    gate = asyncio.Event()
    busy_until(hub_launcher, gate)
    hub_launcher.scripts = [claims_done]
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    user, held = await hold_opening(running, source, hub)
    gate.set()
    await quiet_within(0.5)
    stopped = await running.ask(StopBatch(name="bug-sweep"))
    deleted = await running.ask(DeleteBatch(name="bug-sweep"))
    held.release.set()
    await quiet_within(0.5)
    assert not await _opens_batch_session(running)

    await running.start(hub_spec("/src/one"))
    await eventually_awaited(lambda: _opens_batch_session(running))
    await started(running, source, "one")
    await running.end_auto("one", summary="again")
    landed = await running.until(lambda batch: batch.handoffs.landed == 1)
    await user.close()
    await running.close()

    assert isinstance(stopped, CommandAccepted)
    assert isinstance(deleted, CommandAccepted)
    assert landed.handoffs == HandoffCounts(landed=1)


async def _opens_batch_session(running: Running) -> bool:
    """Whether the hub's open session is the batch ``bug-sweep``'s, as the catalog says, read
    without attaching to it, which would publish its state."""
    entry = await running.entry("hub")
    return any(session.active and session.name == "batch: bug-sweep" for session in entry.sessions)


async def test_a_hub_task_giving_up_counts_failed_and_the_repository_moves_on() -> None:
    hub, hub_launcher = batch_host("hub")
    hub_launcher.scripts = [gives_up]
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    await running.start(hub_spec("/src/one"))
    await started(running, source, "one")

    await running.end_auto("one", summary="S")
    batch = await running.until(lambda batch: batch.handoffs.failed == 1)
    await running.close()

    assert batch.handoffs == HandoffCounts(failed=1)
    assert (batch.repos[0].stage, batch.repos[0].state) == (1, "running")


async def test_a_hub_task_whose_merge_did_not_land_counts_failed_until_one_lands() -> None:
    hub, hub_launcher = batch_host("hub")
    tree = None if hub.agents is None else hub.agents.tree
    assert isinstance(tree, FakeTree)
    tree.merges = [Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")]
    source = AgentSource()
    running = Running(source, hosts=(hub,))

    async def conflicts_first(call: Call) -> TurnEndReason:
        snapshot = await running.snapshot("hub")
        task_id = next(task.id for task in snapshot.tasks if task.status == "running")
        await hub.outbox.put(TaskMerged(task_id=task_id, result="conflict"))
        return await claims_done(call)

    # The first task's merge conflicts; the second's is told conflicting, then lands.
    hub_launcher.scripts = [claims_done, conflicts_first]
    await running.begin()
    await running.start(hub_spec("/src/one", handoffs=(HANDOFF, HANDOFF)))
    await started(running, source, "one")

    await running.end_auto("one", summary="first")
    await running.until(lambda batch: batch.handoffs.failed == 1)
    await running.end_auto("one", summary="second")
    batch = await running.until(lambda batch: batch.handoffs.landed == 1)
    await running.close()

    assert batch.handoffs == HandoffCounts(landed=1, failed=1)


async def test_a_stopped_batch_holds_its_handoffs_and_resuming_adds_them() -> None:
    hub, hub_launcher = batch_host("hub")
    hub_launcher.scripts = [claims_done]
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    await running.start(hub_spec("/src/one"))
    await started(running, source, "one")
    await eventually_awaited(lambda: _hub_session_open(running))

    await running.ask(StopBatch(name="bug-sweep"))
    await running.end_auto("one", summary="S")
    held = await running.until(lambda batch: batch.handoffs.queued == 1)
    await quiet_within(0.5)
    stopped_tasks = (await running.snapshot("hub")).tasks
    await running.ask(ResumeBatch(name="bug-sweep"))
    batch = await running.until(lambda batch: batch.handoffs.landed == 1)
    await running.close()

    assert held.state == "stopped"
    assert stopped_tasks == ()
    assert batch.handoffs == HandoffCounts(landed=1)


async def _hub_session_open(running: Running) -> bool:
    """Whether the hub's open session is the batch's."""
    entry = await running.entry("hub")
    return any(session.active and session.name == "batch: bug-sweep" for session in entry.sessions)


async def test_stopping_now_cancels_the_hubs_run_and_its_task_counts_failed() -> None:
    hub, hub_launcher = batch_host("hub")
    hub_launcher.scripts = [hangs]
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    await running.start(hub_spec("/src/one"))
    await started(running, source, "one")

    await running.end_auto("one", summary="S")
    await asyncio.wait_for(launched(hub_launcher), 5)
    await running.ask(StopBatch(name="bug-sweep", mode="now"))
    batch = await running.until(lambda batch: batch.handoffs.failed == 1)
    await running.close()

    assert batch.state == "stopped"
    assert batch.handoff_tasks == ()


async def test_handoffs_queued_in_the_record_are_added_as_the_server_starts_again() -> None:
    hub, hub_launcher = batch_host("hub")
    hub_launcher.scripts = [claims_done]
    kept = BatchSummary(
        name="bug-sweep",
        spec=hub_spec("/src/one"),
        state="finished",
        repos=(progress("/src/one", "done", stage=1),),
        handoffs=HandoffCounts(queued=1),
        handoff_queue=("Add one.",),
    )
    running = Running(AgentSource(), store=FakeBatchStore(kept), hosts=(hub,))

    await running.begin()
    batch = await running.until(lambda batch: batch.handoffs.landed == 1)
    snapshot = await running.snapshot("hub")
    await running.close()

    assert [task.task.prompt for task in snapshot.tasks] == ["Add one."]
    assert batch.handoff_queue == ()


async def test_a_hub_that_cannot_be_served_is_logged_and_tried_again_later(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = AgentSource()
    source.facts["/src/hub"] = PathFacts(kind="repository", resolved="/elsewhere/hub")
    running = Running(source)
    await running.begin()

    await running.start(hub_spec("/src/one"))
    await asyncio.wait_for(logged(caplog, "Couldn't hand a batch's results to its hub"), 5)
    await asyncio.wait_for(running.sleeps.asleep.wait(), 5)
    await running.close()


async def test_a_hub_session_that_cannot_be_opened_keeps_its_handoffs_queued() -> None:
    saved = SessionRecord(id="saved", name="batch: bug-sweep", created=WHEN, last_active=WHEN)
    hub, hub_launcher = batch_host("hub", saved=(saved,), elsewhere=frozenset({"saved"}))
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    await running.start(hub_spec("/src/one"))
    await started(running, source, "one")

    await running.end_auto("one", summary="S")
    batch = await running.until(lambda batch: batch.handoffs.queued == 1)
    await quiet_within(0.5)
    await running.close()

    assert running.store.kept["bug-sweep"].handoff_queue == batch.handoff_queue
    assert hub_launcher.launches == []


async def test_a_hub_refusing_the_task_counts_it_failed() -> None:
    source = AgentSource()
    running = Running(source, hosts=(coderless_host("hub"),))
    await running.begin()
    await running.start(hub_spec("/src/one"))
    await started(running, source, "one")

    await running.end_auto("one", summary="S")
    batch = await running.until(lambda batch: batch.handoffs.failed == 1)
    await running.close()

    assert batch.handoff_queue == ()
    assert batch.handoff_tasks == ()
