"""Counting a batch's hub task while a set holds the hub's merges: a task that completes while
held, its work waiting in the hub's tree, isn't counted till that work lands, landed, or fails to,
failed, as the hub's snapshot says too once the runner starts again; each piece of stacked work
that fails to land counts failed, however its session's state is told meanwhile."""

import itertools
from datetime import UTC, datetime

from orbit.agent import HostParts, WorkspaceHost
from orbit.agent.application.outbox import TRANSCRIPT_LENGTH
from orbit.agent.application.ports import Merge, ReadFailed
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.sessions import SavedWaiting, SessionRecord
from orbit.protocol import (
    Event,
    EventEnvelope,
    Notice,
    SessionStateChanged,
    TaskMerged,
    TaskSpec,
    TaskState,
)
from orbit.protocol.batches import BatchSpec, BatchSummary, HandoffCounts
from tests.agent_fakes import (
    LINT,
    FakeStore,
    ScriptedLauncher,
    Ticks,
    agents_for,
    board_of,
    chats,
    checking,
    claims_done,
    work_lane_of,
)
from tests.batch_fakes import STAGES, FakeBatchStore, progress
from tests.batch_runner_fakes import TURNS, AgentSource, Running, launched
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import FAILED, NO_REVIEW, STRESS, LandingTree, SetSteps, parts_of
from tests.waiting import eventually

CONFLICT = Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")
SPEC = BatchSpec(
    name="bug-sweep",
    repos=("/src/one",),
    hub="/src/hub",
    stages=(STAGES[0].model_copy(update={"handoff": "Add {repo}: {summary}"}),),
)

TWO_REPOS = SPEC.model_copy(update={"repos": ("/src/one", "/src/two")})


WHEN = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)


def hub_host(
    store: FakeStore, tree: LandingTree, steps: SetSteps | None = None, coders: int = 1
) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """The host of the workspace ``hub``, at ``/src/hub``, keeping its sessions in ``store`` and
    landing its coders' work in ``tree``, its checks coming out as ``steps`` say, by default
    its stress set, which holds merges, passing when run, and its launcher, whose ``coders``
    each claim their task done."""
    checks = checking((LINT,), steps or SetSteps(stress=[True]))
    agents, launcher = agents_for(
        *[claims_done] * coders,
        root="/src/hub",
        tokens="hub-token",
        task_checks=checks.task_checks,
        sets=(STRESS,),
        triggers=NO_REVIEW,
        tree=tree,
    )
    launcher.planner_turns = [chats] * TURNS
    numbers = itertools.count(1)
    host = WorkspaceHost(
        HostParts(
            agents=agents,
            workspace="/src/hub",
            workspace_id="hub",
            new_id=lambda: f"hub-{next(numbers)}",
            store=store,
            clock=Ticks(),
            verification=checks.verification,
        )
    )
    return host, launcher


def held_hub(
    tree: LandingTree, steps: SetSteps | None = None, coders: int = 1
) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """A :func:`hub_host` landing in ``tree``, checking as ``steps`` say, with ``coders``
    coders, that restores a hold on merges, which its stress set lifts once run."""
    store = FakeStore()
    store.holds = (Hold("stress", "base", "Stress tests", FAILED, 1),)
    return hub_host(store, tree, steps, coders)


def completed(hub: WorkspaceHost) -> bool:
    """Whether the hub's task completed."""
    return any(task.status == "completed" for task in board_of(hub).tasks)


async def held_batch(
    tree: LandingTree, steps: SetSteps | None = None
) -> tuple[Running, WorkspaceHost]:
    """The batch runner and its hub, landing in ``tree``, checked as ``steps`` say, once the
    batch's hub task completed while held."""
    hub, _ = held_hub(tree, steps)
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    _, holds = parts_of(hub)
    await eventually(lambda: holds.held)
    await running.start(SPEC)
    await running.until(lambda batch: batch.repos[0].state == "running")
    await launched(source.launchers["one"])
    await running.end_auto("one", summary="Fixed it.")
    await eventually(lambda: completed(hub))
    await quiet_within(0.5)
    return running, hub


async def held_then_released(
    tree: LandingTree, steps: SetSteps | None = None
) -> tuple[BatchSummary, BatchSummary]:
    """The batch as its hub task completed while held, and once the hold lifted and its work
    landing in ``tree``, checked as ``steps`` say, was counted."""
    running, hub = await held_batch(tree, steps)
    sets, _ = parts_of(hub)
    held = running.store.kept["bug-sweep"]
    sets.run("stress", "nightly")
    counted = await running.until(lambda batch: batch.handoffs.landed + batch.handoffs.failed > 0)
    await running.close()
    return held, counted


async def test_a_held_hub_task_whose_landing_conflicts_counts_failed() -> None:
    held, counted = await held_then_released(LandingTree(CONFLICT))

    assert (held.handoffs, len(held.handoff_tasks)) == (HandoffCounts(), 1)
    assert counted.handoffs == HandoffCounts(failed=1)


async def test_a_held_hub_task_whose_landing_merges_counts_landed() -> None:
    held, counted = await held_then_released(LandingTree())

    assert (held.handoffs, len(held.handoff_tasks)) == (HandoffCounts(), 1)
    assert counted.handoffs == HandoffCounts(landed=1)


async def test_a_held_hub_task_whose_recheck_after_a_rebase_fails_counts_failed() -> None:
    steps = SetSteps(stress=[True])
    steps.task_results = [True, False]
    held, counted = await held_then_released(LandingTree(Merge("rebased")), steps)

    assert (held.handoffs, len(held.handoff_tasks)) == (HandoffCounts(), 1)
    assert counted.handoffs == HandoffCounts(failed=1)


async def test_a_held_hub_task_stays_uncounted_as_its_session_is_told_not_open() -> None:
    running, hub = await held_batch(LandingTree())
    closed = SessionStateChanged(
        session=hub.saved_session.id, active=False, state="idle", viewers=0
    )

    running.runner.observe("hub", EventEnvelope(seq=1, payload=closed))
    await quiet_within(0.5)
    held = running.store.kept["bug-sweep"]
    await running.close()

    assert (held.handoffs, len(held.handoff_tasks)) == (HandoffCounts(), 1)


def check_state_after_merges(hub: WorkspaceHost) -> None:
    """Have ``hub`` publish its state as soon as its work lane publishes each merge, as a
    viewer attaching meanwhile would."""
    lane = work_lane_of(hub)
    assert lane is not None
    publish = lane._publish

    async def publish_then_check(event: Event) -> None:
        await publish(event)
        if isinstance(event, TaskMerged):
            hub.check_state()

    lane._publish = publish_then_check


def tasks_completed(hub: WorkspaceHost) -> int:
    """How many of the hub's tasks completed."""
    return sum(task.status == "completed" for task in board_of(hub).tasks)


async def test_two_held_hub_tasks_whose_stacked_landing_conflicts_both_count_failed() -> None:
    hub, _ = held_hub(LandingTree(CONFLICT), coders=2)
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    sets, holds = parts_of(hub)
    await eventually(lambda: holds.held)
    check_state_after_merges(hub)
    await running.start(TWO_REPOS)
    await running.until(lambda batch: all(repo.state == "running" for repo in batch.repos))
    for name in ("one", "two"):
        await launched(source.launchers[name])
        await running.end_auto(name, summary="Fixed it.")
    await eventually(lambda: tasks_completed(hub) == 2)
    await quiet_within(0.5)
    sets.run("stress", "nightly")
    counted = await running.until(lambda batch: batch.handoffs.landed + batch.handoffs.failed == 2)
    await running.close()

    assert counted.handoffs == HandoffCounts(failed=2)


def saved_hub(done: TaskState, *events: Event, waiting: tuple[SavedWaiting, ...] = ()) -> FakeStore:
    """A store holding the hub's batch session, saved with its task ``done``, the work
    ``waiting`` for merges to resume, having logged ``events``, in order."""
    store = FakeStore()
    store.saved.append(
        SessionRecord(
            id="saved",
            name="batch: bug-sweep",
            created=WHEN,
            last_active=WHEN,
            tasks=(done,),
            last_task=1,
            waiting=waiting,
        )
    )
    store.logged.extend(
        EventEnvelope(seq=seq, session="saved", payload=event)
        for seq, event in enumerate(events, start=1)
    )
    return store


def handing_off(store: FakeStore, hub: WorkspaceHost | None = None) -> Running:
    """The batch runner, its batch finished with its hub task ``1`` yet to land or fail, its
    hub ``hub``, by default one whose sessions are kept in ``store``."""
    hub = hub or hub_host(store, LandingTree())[0]
    kept = BatchSummary(
        name="bug-sweep",
        spec=SPEC,
        state="finished",
        repos=(progress("/src/one", "done", stage=1),),
        handoff_tasks=("1",),
    )
    return Running(AgentSource(), store=FakeBatchStore(kept), hosts=(hub,))


DONE = TaskState(id="1", task=TaskSpec(prompt="Add one."), status="completed")
UNLANDED = TaskMerged(task_id="1", result="conflict", detail=CONFLICT.detail)
REBASED = TaskMerged(task_id="1", result="rebased", detail="The work is on orbit/coder.")


async def test_a_hub_task_whose_landing_failed_while_the_runner_was_down_counts_failed() -> None:
    running = handing_off(saved_hub(DONE, UNLANDED))

    await running.begin()
    batch = await running.until(lambda batch: batch.handoffs.landed + batch.handoffs.failed > 0)
    await running.close()

    assert batch.handoffs == HandoffCounts(failed=1)
    assert batch.handoff_tasks == ()


async def test_a_hub_task_whose_failed_landing_is_older_than_the_transcript_counts_failed() -> None:
    conflicted = DONE.model_copy(update={"merge": "conflict"})
    later = [Notice(message=f"Note {each}.") for each in range(TRANSCRIPT_LENGTH)]
    running = handing_off(saved_hub(conflicted, UNLANDED, *later))

    await running.begin()
    batch = await running.until(lambda batch: batch.handoffs.landed + batch.handoffs.failed > 0)
    await running.close()

    assert batch.handoffs == HandoffCounts(failed=1)


async def test_a_hub_task_whose_work_was_left_rebased_off_the_base_counts_failed() -> None:
    rebased = DONE.model_copy(update={"merge": "rebased"})
    later = [Notice(message=f"Note {each}.") for each in range(TRANSCRIPT_LENGTH)]
    running = handing_off(saved_hub(rebased, REBASED, *later))

    await running.begin()
    batch = await running.until(lambda batch: batch.handoffs.landed + batch.handoffs.failed > 0)
    await running.close()

    assert batch.handoffs == HandoffCounts(failed=1)


async def test_a_hub_task_whose_logged_merge_left_it_rebased_counts_failed() -> None:
    running = handing_off(saved_hub(DONE, REBASED))

    await running.begin()
    batch = await running.until(lambda batch: batch.handoffs.landed + batch.handoffs.failed > 0)
    await running.close()

    assert batch.handoffs == HandoffCounts(failed=1)


async def test_a_hub_task_stays_uncounted_while_its_transcript_cant_be_read_till_it_can() -> None:
    store = saved_hub(DONE, UNLANDED)
    unreadable = ["The database is locked."]

    async def read(session_id: str) -> None:
        if unreadable:
            raise ReadFailed(unreadable[0])

    store.on_recent = read
    running = handing_off(store)

    await running.begin()
    await running.sleeps.asleep.wait()
    await quiet_within(0.5)
    held = running.store.kept["bug-sweep"]
    unreadable.clear()
    await running.sleeps.wake()
    counted = await running.until(lambda batch: batch.handoffs.landed + batch.handoffs.failed > 0)
    await running.close()

    assert held.handoffs == HandoffCounts()
    assert held.handoff_tasks == ("1",)
    assert counted.handoffs == HandoffCounts(failed=1)
    assert counted.handoff_tasks == ()


async def test_a_hub_task_whose_work_waits_as_the_hub_opens_counts_once_the_hold_lifts() -> None:
    store = saved_hub(DONE, waiting=(SavedWaiting(state=DONE, count=1),))
    store.holds = (Hold("stress", "base", "Stress tests", FAILED, 1),)
    hub, _ = hub_host(store, LandingTree())
    running = handing_off(store, hub)
    sets, holds = parts_of(hub)

    await running.begin()
    await eventually(lambda: holds.held)
    await eventually(lambda: hub.saved_session.id == "saved")
    await quiet_within(0.5)
    held = running.store.kept["bug-sweep"]
    sets.run("stress", "nightly")
    counted = await running.until(lambda batch: batch.handoffs.landed + batch.handoffs.failed > 0)
    await running.close()

    assert (held.handoffs, held.handoff_tasks) == (HandoffCounts(), ("1",))
    assert counted.handoffs == HandoffCounts(landed=1)
    assert counted.handoff_tasks == ()
