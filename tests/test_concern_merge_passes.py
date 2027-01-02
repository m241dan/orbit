import asyncio
from functools import partial
from typing import Any

from orbit.agent.application.ports import Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.reviews import word_concern_body
from orbit.protocol import (
    CODER,
    REVIEWER,
    RemoveTask,
    RunTasks,
    TaskState,
    TaskStatus,
    TurnEndReason,
)
from tests.agent_fakes import (
    LINT,
    TRIGGERS,
    Call,
    FakeStore,
    FakeTree,
    Script,
    board_of,
    checking,
    claims_done,
    counted_on,
    greeted,
    read_reviews,
    send,
    session_for,
    settle,
    start,
)
from tests.lens_sessions import LENS_TRIGGERS, ROLES_WITH_LENSES
from tests.merge_hold_helpers import (
    FAILED,
    STRESS,
    LandingTree,
    SetSteps,
    list_waiting_to_merge,
    parts_of,
    reviews,
    status,
    waits_for,
)
from tests.waiting import eventually

CONCERN = "retries aren't bounded"
SUMMARY = f"Bound the retries\nConcern: {CONCERN}"
FIX_CONCERN = "the fix skips the cache"
FIX_SUMMARY = f"Fix it\nConcern: {FIX_CONCERN}"
KEPT = Hold("stress", "base", "Stress tests", FAILED, 1)


async def reports_nothing(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("complete_task", summary="Looked")
    return "completed"


def dismisses(replies: list[Reply]) -> Script:
    async def merge(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append(await call("complete_task", summary="Merged"))
        replies.append(await call("dismiss_finding", finding="F1", reason="Bounded by callers."))
        await call("complete_task", summary="Merged")
        return "completed"

    return merge


def files_concern(replies: list[Reply]) -> Script:
    async def merge(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append(
            await call("suggest_task", title="Bound retries", prompt="Bound.", findings=["F1"])
        )
        await call("complete_task", summary="Merged")
        return "completed"

    return merge


def lensing(*scripts: Script, merges: tuple[Script, ...] = (), **options: Any) -> WorkspaceHost:
    defaults: dict[str, Any] = {
        "roles": ROLES_WITH_LENSES,
        "triggers": LENS_TRIGGERS,
        "tree": FakeTree(),
    }
    session, _, _ = session_for(*scripts, reviewers=merges, review=True, **(defaults | options))
    return session


def merge_prompts(session: WorkspaceHost) -> list[str]:
    return [state.task.prompt for state in reviews(session)]


def concern_paragraph(number: int, concern: str, task_id: str) -> str:
    return f"F{number} · coder · normal: {concern}\n{word_concern_body(task_id)}"


def findings_of(state: TaskState) -> list[tuple[str, str, str, str | None, str | None]]:
    return [(f.id, f.lens, f.outcome, f.task, f.reason) for f in state.findings]


async def test_a_concern_reaches_a_merge_pass_though_every_lens_reports_nothing() -> None:
    replies: list[Reply] = []
    session = lensing(
        partial(claims_done, summary=SUMMARY),
        reports_nothing,
        reports_nothing,
        merges=(dismisses(replies),),
    )
    await start(session)
    await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert merge_prompts(session) == [
        "Merge the findings of the review of commit c1\n\n" + concern_paragraph(1, CONCERN, "1")
    ]
    assert [(reply.text, reply.is_error) for reply in replies] == [
        (
            "Decide every finding first: F1 has no outcome. File them with suggest_task or dismiss"
            " them with dismiss_finding.",
            True,
        ),
        ("Dismissed F1.", False),
    ]
    coder = board_of(session).get("1")
    assert findings_of(coder) == [("F1", CODER, "dismissed", None, "Bounded by callers.")]
    assert status(session, "4")() == "completed"


async def test_a_summary_without_a_concern_and_clean_lenses_queue_no_merge_pass() -> None:
    session = lensing(claims_done, reports_nothing, reports_nothing, merges=(claims_done,))
    await start(session)
    await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert merge_prompts(session) == []
    assert board_of(session).get("1").findings == ()


async def test_a_concern_with_no_lens_booked_starts_no_group_and_queues_no_merge_pass() -> None:
    session = lensing(
        partial(claims_done, summary=SUMMARY), merges=(claims_done,) * 2, triggers=TRIGGERS
    )
    await start(session)
    await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert len(merge_prompts(session)) == 1
    assert board_of(session).get("1").findings == ()


async def test_a_filed_concern_is_fixed_as_its_task_lands_and_the_fixs_concern_is_merged() -> None:
    filed: list[Reply] = []
    dismissed: list[Reply] = []
    session = lensing(
        partial(claims_done, summary=SUMMARY),
        reports_nothing,
        reports_nothing,
        partial(claims_done, summary=FIX_SUMMARY),
        reports_nothing,
        reports_nothing,
        merges=(files_concern(filed), dismisses(dismissed)),
    )
    await start(session)
    await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert [reply.text for reply in filed] == ["Queued as task 5."]
    tasks = board_of(session).tasks
    assert [(t.task.role, t.batch, t.status) for t in tasks] == [
        (CODER, None, "completed"),
        ("bugs-reviewer", None, "completed"),
        ("tests-reviewer", None, "completed"),
        (REVIEWER, None, "completed"),
        (CODER, "batch-1", "completed"),
        ("bugs-reviewer", None, "completed"),
        ("tests-reviewer", None, "completed"),
        (REVIEWER, None, "completed"),
    ]
    assert findings_of(tasks[0]) == [("F1", CODER, "fixed", "5", None)]
    assert merge_prompts(session)[1].endswith(concern_paragraph(1, FIX_CONCERN, "5"))
    assert findings_of(tasks[4]) == [("F1", CODER, "dismissed", None, "Bounded by callers.")]


def has_status(session: WorkspaceHost, task_id: str, wanted: TaskStatus) -> bool:
    state = board_of(session).find(task_id)
    return state is not None and state.status == wanted


async def test_a_filed_concern_is_fixed_though_the_task_that_raised_it_was_removed() -> None:
    store, landing = FakeStore(), asyncio.Event()
    session = lensing(
        partial(claims_done, summary=SUMMARY),
        reports_nothing,
        reports_nothing,
        waits_for(landing),
        reports_nothing,
        reports_nothing,
        merges=(files_concern([]),),
        store=store,
    )
    await start(session)
    await eventually(lambda: has_status(session, "5", "running"))
    await send(session, RemoveTask(task_id="1"))
    await eventually(lambda: board_of(session).find("1") is None)
    landing.set()
    await asyncio.wait_for(settle(session), 10)
    await session.close()

    outcomes = [
        (finding.role, finding.outcome, finding.task)
        for record in store.saved
        if record.reviews is not None
        for group in record.reviews.groups.values()
        for finding in group.findings
    ]
    assert outcomes[-1] == (CODER, "fixed", "5")


def held(store: FakeStore, tree: LandingTree, *scripts: Script, **options: Any) -> WorkspaceHost:
    store.holds = (KEPT,)
    return lensing(
        *scripts,
        verification=checking((LINT,), SetSteps(stress=[True])),
        sets=(STRESS,),
        tree=tree,
        store=store,
        **options,
    )


def stall_until(stalled: list[asyncio.Event]) -> Script:
    gate = asyncio.Event()
    stalled.append(gate)

    async def stalls(call: Call) -> TurnEndReason:
        await call("get_task")
        gate.set()
        await asyncio.Event().wait()
        return "completed"

    return stalls


async def test_a_concern_of_held_work_reaches_the_merge_pass_after_a_restart() -> None:
    store, tree, stalled = FakeStore(), LandingTree(), list[asyncio.Event]()
    lenses = [stall_until(stalled), stall_until(stalled)]
    first = held(store, tree, partial(claims_done, summary=SUMMARY), *lenses)
    _, holds = parts_of(first)
    await greeted(first)
    await eventually(lambda: holds.held)
    await start(first, "Bound the retries.")
    await eventually(lambda: list_waiting_to_merge(first) == ("1",))
    await asyncio.wait_for(asyncio.gather(*(gate.wait() for gate in stalled)), 10)
    await first.close()

    replies: list[Reply] = []
    reopened = held(store, tree, merges=(dismisses(replies),), new_id=lambda: "session-2")
    await reopened.open_latest()
    await counted_on(reopened)
    sets, holds = parts_of(reopened)
    await eventually(lambda: holds.held and list_waiting_to_merge(reopened) == ("1",))
    await send(reopened, RunTasks())
    sets.run("stress", "nightly")
    await eventually(lambda: has_status(reopened, "4", "completed"))
    await eventually(lambda: list_waiting_to_merge(reopened) == ())
    await reopened.close()

    assert merge_prompts(reopened) == [
        "Merge the findings of the review of commit c1\n\n" + concern_paragraph(1, CONCERN, "1")
    ]
    assert len(board_of(reopened).tasks) == 4


async def test_a_review_stopped_by_a_restart_reopens_with_its_concern_for_the_merge_pass() -> None:
    store, stalled = FakeStore(), asyncio.Event()

    async def stalls(call: Call) -> TurnEndReason:
        await call("get_task")
        stalled.set()
        await asyncio.Event().wait()
        return "completed"

    first = lensing(partial(claims_done, summary=SUMMARY), reports_nothing, stalls, store=store)
    await start(first)
    await asyncio.wait_for(stalled.wait(), 10)
    await first.close()
    [saved] = read_reviews(store).groups.values()
    assert [(f.id, f.role, f.title) for f in saved.findings] == [("F1", CODER, CONCERN)]

    replies: list[Reply] = []
    reopened = lensing(merges=(dismisses(replies),), store=store, new_id=lambda: "session-2")
    await reopened.open_latest()
    await send(reopened, RunTasks())
    await asyncio.wait_for(settle(reopened), 10)
    await reopened.close()

    assert merge_prompts(reopened) == [
        "Merge the findings of the review of commit c1\n\n" + concern_paragraph(1, CONCERN, "1")
    ]
    assert replies[0].is_error
    assert findings_of(board_of(reopened).get("1"))[0][2] == "dismissed"
