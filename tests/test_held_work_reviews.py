import asyncio
from typing import Any

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import CheckoutFailed, Merge
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.reviews import BookedReview, ReviewLimits, ReviewPlanner
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet, VerificationStep
from orbit.execution import ignore_awaited
from orbit.protocol import (
    BUGS_REVIEWER,
    REVIEWER,
    MergeHold,
    TaskSpec,
    TaskState,
    TaskStatus,
    TurnEndReason,
)
from orbit.tracing import NoSpan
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
    desk_for,
    greeted,
    lane_of,
    review_hooks_for,
    session_for,
    snapshot_of,
    start,
)
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR
from tests.lens_sessions import (
    CRASH,
    LENS_TRIGGERS,
    ROLES_WITH_LENSES,
    TESTS,
    Cast,
    files,
    finds,
    held_session,
    titled,
)
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import (
    FAILED,
    STRESS,
    LandingTree,
    Seen,
    SetSteps,
    list_waiting_to_merge,
    parts_of,
    reviews,
    status,
    waits_for,
)
from tests.waiting import eventually

KEPT = Hold("stress", "base", "Stress tests", FAILED, 1)
LANDING = "landing"
LANDING_SET = CheckSet(LANDING, (VerificationStep("Landing", (LANDING,), LANDING),))
ON_LANDING = {**TRIGGERS, LANDING: Trigger(on="task_landed", checks=LANDING)}


def holding(store: FakeStore, steps: SetSteps, *tasks: str, **options: Any) -> WorkspaceHost:
    store.holds = (KEPT,)
    return unheld(store, steps, *tasks, **options)


def unheld(store: FakeStore, steps: SetSteps, *tasks: str, **options: Any) -> WorkspaceHost:
    defaults: dict[str, Any] = {
        "review": True,
        "tree": LandingTree(),
        "reviewers": (claims_done,) * 4,
    }
    session, _, _ = session_for(
        *(claims_done for _ in tasks),
        verification=checking((LINT,), steps),
        sets=(STRESS, LANDING_SET),
        store=store,
        triggers=ON_LANDING,
        **(defaults | options),
    )
    return session


def stalls(reached: asyncio.Event) -> Script:
    async def stall(call: Call) -> TurnEndReason:
        await call("get_task")
        reached.set()
        await asyncio.Event().wait()
        return "completed"

    return stall


def landing_steps() -> SetSteps:
    return SetSteps(stress=[True] * 3, landing=[True] * 3)


async def complete_held(session: WorkspaceHost, *prompts: str) -> None:
    _, holds = parts_of(session)
    await greeted(session)
    await eventually(lambda: holds.held)
    await start(session, *prompts)
    ids = tuple(str(number) for number in range(1, len(prompts) + 1))
    await eventually(lambda: list_waiting_to_merge(session) == ids)


async def lift_hold(session: WorkspaceHost) -> None:
    sets, holds = parts_of(session)
    sets.run("stress", "nightly")
    await eventually(lambda: not holds.held and list_waiting_to_merge(session) == ())


def reviewed(session: WorkspaceHost) -> list[tuple[str, ...]]:
    return [state.reviewed for state in reviews(session)]


async def settle_landing(session: WorkspaceHost, steps: SetSteps, landings: int) -> None:
    await eventually(lambda: steps.runs.count(LANDING) == landings)
    assert await quiet_within(1)


async def test_held_work_is_reviewed_as_it_waits_and_not_again_as_it_lands() -> None:
    store, steps = FakeStore(), landing_steps()
    session = holding(store, steps, "Add A.")
    await complete_held(session, "Add A.")
    await eventually(lambda: reviewed(session) == [("1",)])
    assert steps.runs.count(LANDING) == 0
    await eventually(lambda: [each.reviewed for each in store.saved[-1].waiting] == ["booked"])

    await lift_hold(session)
    await settle_landing(session, steps, 1)
    await session.close()

    assert reviewed(session) == [("1",)]


async def test_two_pieces_stacked_waiting_each_get_their_own_review_once() -> None:
    steps = landing_steps()
    session = holding(FakeStore(), steps, "Add A.", "Add B.")
    await complete_held(session, "Add A.", "Add B.")
    await eventually(lambda: sorted(reviewed(session)) == [("1",), ("2",)])

    await lift_hold(session)
    await settle_landing(session, steps, 2)
    await session.close()

    assert sorted(reviewed(session)) == [("1",), ("2",)]


async def test_without_a_hold_the_review_and_the_landing_set_come_once_at_the_landing() -> None:
    steps = landing_steps()
    session = unheld(FakeStore(), steps, "Add A.")
    await greeted(session)
    await start(session, "Add A.")
    await eventually(lambda: status(session, "1")() == "completed")
    await settle_landing(session, steps, 1)
    await session.close()

    assert reviewed(session) == [("1",)]


async def reopen(store: FakeStore, steps: SetSteps, **options: Any) -> WorkspaceHost:
    reopened = holding(store, steps, new_id=lambda: "session-2", **options)
    await reopened.open_latest()
    await counted_on(reopened)
    _, holds = parts_of(reopened)
    await eventually(lambda: holds.held and list_waiting_to_merge(reopened) == ("1",))
    return reopened


async def test_held_work_booked_before_a_restart_lands_after_it_without_a_second_review() -> None:
    store, tree, reviewing = FakeStore(), LandingTree(), asyncio.Event()
    first = holding(store, landing_steps(), "Add A.", tree=tree, reviewers=(stalls(reviewing),))
    await complete_held(first, "Add A.")
    await asyncio.wait_for(reviewing.wait(), 10)
    await first.close()
    saved = store.saved[-1]
    assert [each.reviewed for each in saved.waiting] == ["booked"]
    assert saved.reviews is not None
    assert [job.reviewed for job in saved.reviews.jobs.values()] == [("1",)]

    steps = landing_steps()
    reopened = await reopen(store, steps, tree=tree)
    await lift_hold(reopened)
    await settle_landing(reopened, steps, 1)
    await reopened.close()

    assert reviewed(reopened) == [("1",)]


async def test_held_work_saved_before_its_review_was_booked_is_reviewed_as_it_lands() -> None:
    store, tree = FakeStore(), LandingTree()
    first = holding(store, landing_steps(), "Add A.", tree=tree, review=False)
    await complete_held(first, "Add A.")
    await first.close()
    assert [each.reviewed for each in store.saved[-1].waiting] == ["at_landing"]

    steps = landing_steps()
    reopened = await reopen(store, steps, tree=tree)
    assert reviewed(reopened) == []
    await lift_hold(reopened)
    await eventually(lambda: reviewed(reopened) == [("1",)])
    await settle_landing(reopened, steps, 1)
    await reopened.close()

    assert reviewed(reopened) == [("1",)]


async def test_a_blocking_finding_on_held_work_gets_a_fix_that_lands_with_that_work() -> None:
    store = FakeStore()
    store.holds = (KEPT,)
    cast = Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [finds(CRASH), finds()],
            "as tests-reviewer": [finds(), finds()],
            "Please fix the crash": [ignore_awaited],
        }
    )
    session = held_session(
        cast,
        files(("Fix the crash", "F1", "blocking")),
        steps=SetSteps(stress=[True]),
        sets=(STRESS,),
        store=store,
    )
    seen = Seen(session)
    _, holds = parts_of(session)
    await greeted(session)
    await eventually(lambda: holds.held)
    await start(session, "Add A.")
    await eventually(lambda: len(titled(session, "Fix the crash")) == 1)
    [fix] = titled(session, "Fix the crash")

    await eventually(lambda: seen.merged() == [("1", "c1"), (fix.id, "c2")])
    await eventually(lambda: len(holds.holds) == 1)
    assert await quiet_within(1)
    shown = await snapshot_of(session)
    seen.close()
    await session.close()

    assert fix.batch == "batch-2" and fix.fixes is None
    assert shown.merge_holds == (
        MergeHold(set="stress", commit="base", reason="Stress tests failed"),
    )
    assert shown.waiting_to_merge == ()


CONFLICT = Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")


async def test_held_work_dropped_after_its_review_leaves_no_open_review() -> None:
    store, steps = FakeStore(), landing_steps()
    session = holding(store, steps, "Add A.", tree=LandingTree(CONFLICT))
    await complete_held(session, "Add A.")
    await eventually(lambda: [state.status for state in reviews(session)] == ["completed"])

    await lift_hold(session)
    assert await quiet_within(1)
    open_batches = lane_of(session).planner.open_batches
    saved = store.saved[-1]
    await session.close()

    assert board_of(session).get("1").merge == "conflict"
    assert open_batches == ()
    assert saved.waiting == ()
    assert saved.reviews is not None and saved.reviews.jobs == {}
    assert reviewed(session) == [("1",)]


class LosingHeld(FakeCheckouts):
    """Checkouts whose make of a commit in :attr:`lost` fails, as the mirror's does once a rebase
    dropped it."""

    def __init__(self, *lost: str) -> None:
        super().__init__()
        self.lost = set(lost)

    async def make(self, workspace_id: str, commit: str, name: str) -> str:
        if commit in self.lost:
            raise CheckoutFailed(f"The mirror has no commit {commit}.")
        return await super().make(workspace_id, commit, name)


class GatedTree(FakeTree):
    """A tree whose read of what landed since a commit waits for :attr:`gate` once it's set up,
    noting the wait in :attr:`reached`."""

    def __init__(self) -> None:
        super().__init__()
        self.gate: asyncio.Event | None = None
        self.reached = asyncio.Event()

    async def landed_since(self, commit: str, until: str | None = None) -> list[str]:
        if self.gate is not None:
            self.reached.set()
            await self.gate.wait()
        return await super().landed_since(commit, until)


NOTE = Trigger(on="task_landed", role="coder", prompt="Note {commit}")


def lane_for(
    checkouts: FakeCheckouts, tree: FakeTree | None = None, reviewer: Script = claims_done
) -> tuple[ReviewLane, Tasks, TaskState]:
    return held_lane(
        checkouts,
        reviewers=(reviewer,),
        tree=tree or FakeTree(),
        triggers={**TRIGGERS, "note": NOTE},
    )


def held_lane(
    checkouts: FakeCheckouts, *scripts: Script, **options: Any
) -> tuple[ReviewLane, Tasks, TaskState]:
    tasks = Tasks(TaskBoard(), ignore_awaited)
    in_mirror = HabitatCheckouts(checkouts, LOCAL_MIRROR)
    desk = desk_for(ignore_awaited, *scripts, habitat_checkouts=in_mirror, **options)
    lane = ReviewLane(desk, tasks, ReviewPlanner(ReviewLimits()), review_hooks_for(desk, tasks))
    desk.report_finding = lane.report
    task_id = tasks.board.add(TaskSpec(prompt="Add A."))
    held = tasks.board.get(task_id).model_copy(update={"status": "completed", "origin": "planner"})
    return lane, tasks, held


def made_commits(checkouts: FakeCheckouts) -> list[str]:
    return [commit for _, commit in checkouts.made]


def prompts(tasks: Tasks, role: str) -> list[str]:
    return [state.task.prompt for state in tasks.board.tasks if state.task.role == role]


async def test_a_held_review_started_after_a_rebased_landing_reads_the_landed_commit() -> None:
    checkouts = LosingHeld("h1")
    lane, tasks, held = lane_for(checkouts)
    assert await lane.book_held(held, "h1", ()) == "booked"
    assert prompts(tasks, "coder") == ["Add A."]

    await lane.landed(held, "c9", NoSpan("none"), (), BookedReview("h1"))
    [review] = [state for state in tasks.board.tasks if state.task.role == REVIEWER]
    lane.kick()
    await eventually(lambda: tasks.board.get(review.id).status == "completed")
    await lane.close()

    assert made_commits(checkouts) == ["c9"]
    assert tasks.board.get(review.id).task.prompt.startswith("Review commit c9")
    assert prompts(tasks, "coder") == ["Add A.", "Note c9"]
    assert len(prompts(tasks, REVIEWER)) == 1


async def test_a_review_started_before_a_rebased_landing_reads_the_landed_commit() -> None:
    checkouts, tree = LosingHeld("h1"), GatedTree()
    lane, tasks, held = lane_for(checkouts, tree)
    assert await lane.book_held(held, "h1", ()) == "booked"
    [review] = [state for state in tasks.board.tasks if state.task.role == REVIEWER]
    tree.gate = asyncio.Event()
    lane.kick()
    await tree.reached.wait()

    await lane.landed(held, "c9", NoSpan("none"), (), BookedReview("h1"))
    tree.gate.set()
    await eventually(lambda: tasks.board.get(review.id).status == "completed")
    await lane.close()

    assert made_commits(checkouts) == ["c9"]


async def test_a_review_whose_held_commit_is_gone_before_any_landing_fails_its_checkout() -> None:
    checkouts = LosingHeld("h1")
    lane, tasks, held = lane_for(checkouts)
    assert await lane.book_held(held, "h1", ()) == "booked"
    [review] = [state for state in tasks.board.tasks if state.task.role == REVIEWER]
    lane.kick()
    await eventually(lambda: tasks.board.get(review.id).status not in ("pending", "running"))
    await lane.close()

    assert made_commits(checkouts) == []


async def test_a_running_review_keeps_its_held_checkout_when_the_work_lands_rebased() -> None:
    checkouts, reviewing = FakeCheckouts(), asyncio.Event()
    lane, tasks, held = lane_for(checkouts, reviewer=waits_for(reviewing))
    assert await lane.book_held(held, "h1", ()) == "booked"
    [review] = [state for state in tasks.board.tasks if state.task.role == REVIEWER]
    lane.kick()
    await eventually(lambda: tasks.board.get(review.id).status == "running")

    await lane.landed(held, "c9", NoSpan("none"), (), BookedReview("h1"))
    reviewing.set()
    await eventually(lambda: tasks.board.get(review.id).status == "completed")
    await lane.close()

    assert made_commits(checkouts) == ["h1"] and checkouts.moves == []


async def test_findings_of_held_work_that_lands_rebased_are_merged_at_the_landed_commit() -> None:
    looking = asyncio.Event()
    cast = Cast({"as bugs-reviewer": [finds(CRASH)], "as tests-reviewer": [finds(gate=looking)]})
    lane, tasks, held = held_lane(
        FakeCheckouts(),
        cast,
        cast,
        reviewers=(claims_done,),
        roles=ROLES_WITH_LENSES,
        triggers=LENS_TRIGGERS,
        tree=FakeTree(),
    )
    assert await lane.book_held(held, "h1", ()) == "booked"
    lane.kick()
    await eventually(lambda: len(cast.briefs) == 2)
    await eventually(lambda: lenses(tasks) == {BUGS_REVIEWER: "completed", TESTS: "running"})

    await lane.landed(held, "c9", NoSpan("none"), (), BookedReview("h1"))
    looking.set()
    await eventually(lambda: len(prompts(tasks, REVIEWER)) == 1)
    await lane.close()

    [merge] = prompts(tasks, REVIEWER)
    assert merge.startswith("Merge the findings of the review of commit c9")


def lenses(tasks: Tasks) -> dict[str | None, TaskStatus]:
    return {
        state.task.role: state.status
        for state in tasks.board.tasks
        if state.task.role in (BUGS_REVIEWER, TESTS)
    }


async def test_held_work_of_a_fix_batch_or_another_origin_books_nothing_early() -> None:
    lane, tasks, held = lane_for(FakeCheckouts())
    batched = held.model_copy(update={"batch": "batch-1"})
    triggered = held.model_copy(update={"origin": "nightly"})

    assert await lane.book_held(batched, "h1", ()) == "at_landing"
    assert await lane.book_held(triggered, "h1", ()) == "at_landing"
    await lane.close()

    assert prompts(tasks, REVIEWER) == []


async def test_held_work_with_no_lens_trigger_listening_is_reviewed_at_its_landing() -> None:
    tasks = Tasks(TaskBoard(), ignore_awaited)
    off = {**TRIGGERS, "review": TRIGGERS["review"].model_copy(update={"enabled": False})}
    desk = desk_for(ignore_awaited, tree=FakeTree(), triggers={**off, "note": NOTE})
    lane = ReviewLane(desk, tasks, ReviewPlanner(ReviewLimits()), review_hooks_for(desk, tasks))
    held = tasks.board.get(tasks.board.add(TaskSpec(prompt="Add A.")))

    assert await lane.book_held(held, "h1", ()) == "at_landing"
    await lane.close()

    assert prompts(tasks, "coder") == ["Add A."]
