"""Counting a batch's hub task while a set holds the hub's merges: a task that completes while
held, its work waiting in the hub's tree, isn't counted till that work lands, landed, or fails to,
failed, as the hub's snapshot says too once the runner starts again."""

import itertools
from datetime import UTC, datetime

from orbit.agent import HostParts, WorkspaceHost
from orbit.agent.application.ports import Merge
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.sessions import SessionRecord
from orbit.protocol import EventEnvelope, TaskMerged, TaskSpec, TaskState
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


WHEN = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)


def hub_host(store: FakeStore, tree: LandingTree) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """The host of the workspace ``hub``, at ``/src/hub``, keeping its sessions in ``store`` and
    landing its coders' work in ``tree``, whose stress set holds merges and passes when run, and
    its launcher, whose coder claims its task done."""
    checks = checking((LINT,), SetSteps(stress=[True]))
    agents, launcher = agents_for(
        claims_done,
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


def held_hub(tree: LandingTree) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """A :func:`hub_host` landing in ``tree`` that restores a hold on merges, which its stress
    set lifts once run."""
    store = FakeStore()
    store.holds = (Hold("stress", "base", "Stress tests", FAILED, 1),)
    return hub_host(store, tree)


def completed(hub: WorkspaceHost) -> bool:
    """Whether the hub's task completed."""
    return any(task.status == "completed" for task in board_of(hub).tasks)


async def held_then_released(tree: LandingTree) -> tuple[BatchSummary, BatchSummary]:
    """The batch as its hub task completed while held, and once the hold lifted and its work
    landing in ``tree`` was counted."""
    hub, _ = held_hub(tree)
    source = AgentSource()
    running = Running(source, hosts=(hub,))
    await running.begin()
    sets, holds = parts_of(hub)
    await eventually(lambda: holds.held)
    await running.start(SPEC)
    await running.until(lambda batch: batch.repos[0].state == "running")
    await launched(source.launchers["one"])
    await running.end_auto("one", summary="Fixed it.")
    await eventually(lambda: completed(hub))
    await quiet_within(0.5)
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


async def test_a_hub_task_whose_landing_failed_while_the_runner_was_down_counts_failed() -> None:
    done = TaskState(id="1", task=TaskSpec(prompt="Add one."), status="completed")
    store = FakeStore()
    store.saved.append(
        SessionRecord(
            id="saved",
            name="batch: bug-sweep",
            created=WHEN,
            last_active=WHEN,
            tasks=(done,),
            last_task=1,
        )
    )
    merged = TaskMerged(task_id="1", result="conflict", detail=CONFLICT.detail)
    store.logged.append(EventEnvelope(seq=1, session="saved", payload=merged))
    hub, _ = hub_host(store, LandingTree())
    kept = BatchSummary(
        name="bug-sweep",
        spec=SPEC,
        state="finished",
        repos=(progress("/src/one", "done", stage=1),),
        handoff_tasks=("1",),
    )
    running = Running(AgentSource(), store=FakeBatchStore(kept), hosts=(hub,))

    await running.begin()
    batch = await running.until(lambda batch: batch.handoffs.landed + batch.handoffs.failed > 0)
    await running.close()

    assert batch.handoffs == HandoffCounts(failed=1)
    assert batch.handoff_tasks == ()
