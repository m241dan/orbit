import asyncio
from functools import partial
from typing import Any

from orbit.agent.application.ports import Merge
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.reviews import CONCERNS_HEADING
from orbit.protocol import TaskMerged
from tests.agent_fakes import (
    LINT,
    REVIEW,
    REVIEW_TRIGGER,
    TRIGGERS,
    FakeStore,
    FakeTree,
    board,
    checking,
    claims_done,
    greeted,
    run,
    session_for,
    start,
    work_lane_of,
)
from tests.merge_hold_helpers import (
    FAILED,
    STRESS,
    LandingTree,
    SetSteps,
    list_waiting_to_merge,
    parts_of,
    reviews,
    status,
)
from tests.waiting import eventually

CONCERN = "retries aren't bounded"
SUMMARY = f"Add the widget\nConcern: {CONCERN}"
CONCERN_LINE = f"- Task 1: {CONCERN}"
KEPT = Hold("stress", "base", "Stress tests", FAILED, 1)
CONFLICT = Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")

TELLING = {
    **TRIGGERS,
    REVIEW: REVIEW_TRIGGER.model_copy(update={"prompt": "Review {commit}.\n\n{concerns}"}),
}


def concerned(summary: str = SUMMARY, **options: Any) -> WorkspaceHost:
    defaults: dict[str, Any] = {
        "reviewers": (claims_done,),
        "review": True,
        "triggers": TELLING,
        "tree": FakeTree(),
    }
    session, _, _ = session_for(partial(claims_done, summary=summary), **(defaults | options))
    return session


def review_prompts(session: WorkspaceHost) -> list[str]:
    return [state.task.prompt for state in reviews(session)]


def concerns_of(session: WorkspaceHost) -> dict[str, tuple[str, ...]]:
    lane = work_lane_of(session)
    assert isinstance(lane, WorkLane)
    return lane._concerns


def held(store: FakeStore, tree: FakeTree) -> WorkspaceHost:
    store.holds = (KEPT,)
    return concerned(
        verification=checking((LINT,), SetSteps(stress=[True])),
        sets=(STRESS,),
        tree=tree,
        store=store,
    )


async def complete_while_held(session: WorkspaceHost) -> None:
    _, holds = parts_of(session)
    await greeted(session)
    await eventually(lambda: holds.held)
    await start(session, "Add the widget.")
    await eventually(lambda: status(session, "1")() == "completed")
    assert list_waiting_to_merge(session) == ("1",)


async def lift_hold(session: WorkspaceHost) -> None:
    sets, holds = parts_of(session)
    sets.run("stress", "nightly")
    await eventually(lambda: not holds.held and list_waiting_to_merge(session) == ())


async def test_held_work_carries_its_concerns_to_its_review_when_it_lands() -> None:
    session = held(FakeStore(), LandingTree())
    await complete_while_held(session)
    assert reviews(session) == []

    await lift_hold(session)
    await eventually(lambda: len(reviews(session)) == 1)
    await session.close()

    [prompt] = review_prompts(session)
    assert prompt == f"Review c1.\n\n{CONCERNS_HEADING}\n{CONCERN_LINE}"


async def test_held_work_whose_stacked_merge_fails_forgets_its_concerns() -> None:
    session = held(FakeStore(), LandingTree(CONFLICT))
    await complete_while_held(session)
    assert concerns_of(session) == {"1": (CONCERN,)}

    await lift_hold(session)
    await session.close()

    assert concerns_of(session) == {}
    assert reviews(session) == []


async def test_work_rebased_onto_a_moved_base_carries_its_concerns_to_the_landed_commit() -> None:
    tree = FakeTree(Merge("rebased"), Merge("merged"))
    tree.rebased_bases = ["moved"]
    session = concerned(tree=tree)

    events = await asyncio.wait_for(run(session), 5)
    await eventually(lambda: len(reviews(session)) == 1)
    await session.close()

    assert TaskMerged(task_id="1", result="merged", commit="c1") in events
    assert review_prompts(session) == [f"Review c1.\n\n{CONCERNS_HEADING}\n{CONCERN_LINE}"]


async def test_work_that_doesnt_merge_forgets_its_concerns_and_books_no_review() -> None:
    session = concerned(tree=FakeTree(CONFLICT))

    events = await asyncio.wait_for(run(session), 5)
    await session.close()

    assert [state.status for state in board(events)] == ["completed"]
    assert concerns_of(session) == {}
    assert reviews(session) == []


async def review_prompt_of(summary: str) -> str:
    session = concerned(summary, triggers=TRIGGERS)
    await asyncio.wait_for(run(session), 5)
    await eventually(lambda: len(reviews(session)) == 1)
    await session.close()
    [prompt] = review_prompts(session)
    return prompt


async def test_a_projects_own_review_template_without_concerns_renders_as_before() -> None:
    with_concern = await review_prompt_of(SUMMARY)
    assert with_concern == await review_prompt_of("Add the widget")
    assert CONCERN not in with_concern


async def test_a_landing_with_reviews_off_drops_its_concerns() -> None:
    session = concerned(review=False)

    await asyncio.wait_for(run(session), 5)
    await session.close()

    assert concerns_of(session) == {}
