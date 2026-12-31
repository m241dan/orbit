from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

import pytest

from orbit.agent.application.ports import Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.merge_holds import (
    FindingHold,
    word_finding_held,
    word_finding_rechecked,
    word_finding_resumed,
    word_unchecked,
)
from orbit.agent.domain.tools import VERIFY_FINDING
from orbit.execution import ignore_awaited
from orbit.protocol import BUGS_REVIEWER, EditTask, RunTasks, TaskState, TurnEndReason
from tests.agent_fakes import (
    Call,
    FakeStore,
    Script,
    errs,
    holds_of,
    lane_of,
    send,
    start,
    turns_of,
)
from tests.lens_sessions import CRASH, ROLES_WITH_LENSES, Act, Cast, finds, held_session, titled
from tests.merge_hold_helpers import LandingTree, Seen
from tests.waiting import eventually

HELD = word_finding_held(FindingHold(BUGS_REVIEWER, "c1", "Fix the crash", "", None), "queued")
UNCHECKED = word_unchecked(BUGS_REVIEWER)
RECHECKED = word_finding_rechecked(BUGS_REVIEWER)
RESUMED = word_finding_resumed(BUGS_REVIEWER)

Reopen = Callable[[WorkspaceHost, TaskState], Awaitable[None]]


FINDS_CRASH = finds(CRASH)


async def left_unchecked(session: WorkspaceHost, seen: Seen) -> TaskState:
    await start(session, "Add A.")
    await eventually(lambda: UNCHECKED in seen.notices())
    [fix] = titled(session, "Fix the crash")
    assert fix.status == "error"
    await eventually(lambda: not turns_of(session).running)
    return fix


async def edits(session: WorkspaceHost, fix: TaskState) -> None:
    task = fix.task.model_copy(update={"prompt": f"{fix.task.prompt}\n\nMind empty input."})
    await send(session, EditTask(task_id=fix.id, task=task))
    await send(session, RunTasks())


async def reruns(session: WorkspaceHost, fix: TaskState) -> None:
    await send(session, RunTasks())


VERIFYING_ROLES = {
    **ROLES_WITH_LENSES,
    BUGS_REVIEWER: ROLES_WITH_LENSES[BUGS_REVIEWER].model_copy(
        update={
            "tools": ROLES_WITH_LENSES[BUGS_REVIEWER].tools.model_copy(
                update={"orbit": (*ROLES_WITH_LENSES[BUGS_REVIEWER].tools.orbit, VERIFY_FINDING)}
            )
        }
    ),
}


def verifies_crash(replies: list[Reply]) -> Act:
    async def act(call: Call) -> None:
        replies.append(await call(VERIFY_FINDING, id="F1", verdict="resolved", note="Fixed."))

    return act


def files_proven(sessions: list[WorkspaceHost]) -> Script:
    async def merge(call: Call) -> TurnEndReason:
        await call("get_task")
        lane = lane_of(sessions[0])
        lane._group_by_batch = {
            batch: replace(
                group,
                findings=tuple(replace(finding, proof="proven") for finding in group.findings),
            )
            for batch, group in lane._group_by_batch.items()
        }
        await call(
            "suggest_task",
            title="Fix the crash",
            prompt="Please fix the crash.",
            findings=["F1"],
            severity="blocking",
        )
        await call("complete_task", summary="Merged")
        return "completed"

    return merge


def proven_cast(replies: list[Reply], *fixes: Act) -> Cast:
    return Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [FINDS_CRASH, verifies_crash(replies), finds()],
            "as tests-reviewer": [finds(), finds(), finds()],
            "Please fix the crash": list(fixes),
        }
    )


def proven_session(replies: list[Reply], *fixes: Act, **options: Any) -> WorkspaceHost:
    sessions: list[WorkspaceHost] = []
    played = proven_cast(replies, *fixes) if fixes else proven_cast(replies, errs, ignore_awaited)
    session = held_session(played, files_proven(sessions), roles=VERIFYING_ROLES, **options)
    sessions.append(session)
    return session


@pytest.mark.parametrize("reopen", [edits, reruns])
async def test_a_proven_findings_errored_fix_run_again_lifts_its_hold_once_its_lens_verifies_it(
    reopen: Reopen,
) -> None:
    replies: list[Reply] = []
    session = proven_session(replies)
    seen = Seen(session)
    fix = await left_unchecked(session, seen)
    await reopen(session, fix)
    await eventually(lambda: RESUMED in seen.notices() or seen.notices().count(UNCHECKED) == 2)
    holds = holds_of(session)
    seen.close()
    await session.close()

    assert [reply.is_error for reply in replies] == [False]
    assert seen.notices() == [HELD, UNCHECKED, RECHECKED, RESUMED]
    assert holds is not None and not holds.held


async def test_a_lifted_proven_holds_review_group_is_let_go_once_its_batches_close() -> None:
    session = proven_session([])
    seen = Seen(session)
    fix = await left_unchecked(session, seen)
    kept = dict(lane_of(session)._group_by_batch)
    assert kept
    await reruns(session, fix)
    await eventually(lambda: RESUMED in seen.notices())
    await eventually(lambda: not turns_of(session).running)
    lane = lane_of(session)
    left = {batch for batch in kept if batch in lane._group_by_batch}
    open_batches = lane.planner.open_batches
    seen.close()
    await session.close()

    assert not open_batches
    assert left == set()


def reopened_proven(store: FakeStore, tree: LandingTree, replies: list[Reply]) -> WorkspaceHost:
    played = Cast({"as bugs-reviewer": [verifies_crash(replies)], "Please fix": [ignore_awaited]})
    return held_session(
        played,
        files_proven([]),
        roles=VERIFYING_ROLES,
        store=store,
        tree=tree,
        new_id=lambda: "session-2",
    )


async def left_unchecked_proven(store: FakeStore, tree: LandingTree) -> None:
    session = proven_session([], errs, store=store, tree=tree)
    seen = Seen(session)
    await left_unchecked(session, seen)
    seen.close()
    await session.close()


async def test_a_proven_findings_errored_fix_run_again_after_a_restart_lifts_its_hold() -> None:
    store, tree, replies = FakeStore(), LandingTree(), list[Reply]()
    await left_unchecked_proven(store, tree)

    reopened = reopened_proven(store, tree, replies)
    await reopened.open_latest()
    again = Seen(reopened)
    holds = holds_of(reopened)
    await eventually(lambda: holds is not None and holds.held)
    await send(reopened, RunTasks())
    await eventually(lambda: RESUMED in again.notices() or UNCHECKED in again.notices())
    again.close()
    await reopened.close()

    assert [reply.is_error for reply in replies] == [False]
    assert again.notices() == [RECHECKED, RESUMED]
    assert holds is not None and not holds.held


async def test_a_restored_review_group_is_kept_while_the_holds_kept_are_unread() -> None:
    store, tree = FakeStore(), LandingTree()
    await left_unchecked_proven(store, tree)
    store.holds_load_failure = "disk gone"

    reopened = reopened_proven(store, tree, [])
    await reopened.open_latest()
    lane = lane_of(reopened)
    restored = dict(lane._group_by_batch)
    lane._prune()
    unread = dict(lane._group_by_batch)
    await reopened.close()

    assert restored and unread == restored
