import asyncio
import json
from collections.abc import Sequence
from functools import partial
from typing import Any

from orbit.agent.application.ports import Reply, TreeFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.endings import QUEUED_BEFORE_LENSES
from orbit.agent.domain.reviews import (
    BLOCKING_REFUSED,
    CONCERNS_HEADING,
    DIFF_HELD,
    MAX_DIFF_CHARACTERS,
    BatchSnapshot,
    CommitReview,
    LaneSnapshot,
    PlannerSnapshot,
    ReviewJob,
    ReviewLimits,
    pause_notice,
)
from orbit.agent.domain.sessions import SessionRecord
from orbit.protocol import (
    BUGS_REVIEWER,
    CODER,
    LENS_REVIEWERS,
    REVIEWER,
    ActivateSession,
    Event,
    Notice,
    ReviewStatus,
    Snapshot,
    TaskListChanged,
    TaskSpec,
    TaskState,
    TaskStatus,
    TurnEndReason,
)
from orbit.wording import NO_STEPS_NOTE
from tests.agent_fakes import (
    SHIPPED_TRIGGERS,
    Call,
    FakeStore,
    FakeTree,
    Script,
    Steps,
    board,
    claims_done,
    files,
    keeps_claiming,
    reports,
    session_for,
    settle,
    start,
    verified,
    verifies,
)
from tests.session_builders import messages, opened, saved, store_with, switching
from tests.task_rows_helpers import held_fields

CODE = ("src/x.py",)

LENS_TRIGGERS = tuple(f"{role.removesuffix('-reviewer')}-review" for role in LENS_REVIEWERS)


def shipped(*scripts: Script, reviewers: tuple[Script, ...] = (), **options: Any) -> WorkspaceHost:
    """A session with the shipped roles and triggers; review pauses after round 1, so a batch gets
    only a verdict-only check."""
    defaults: dict[str, Any] = {
        "triggers": SHIPPED_TRIGGERS,
        "review_limits": ReviewLimits(rounds=1),
        "tree": FakeTree(changes=CODE),
    }
    session, _, _ = session_for(*scripts, reviewers=reviewers, review=True, **(defaults | options))
    return session


LENSES_OFF = {
    name: SHIPPED_TRIGGERS[name].model_copy(update={"enabled": False}) for name in LENS_TRIGGERS
}


def shown(tasks: tuple[TaskState, ...]) -> list[tuple[str, str, str | None, TaskStatus]]:
    return [(t.task.role, t.origin, t.batch, t.status) for t in tasks]


LENS_TASKS = [
    (role, name, None, "completed")
    for role, name in zip(LENS_REVIEWERS, LENS_TRIGGERS, strict=True)
]


async def test_a_landing_queues_the_six_lens_tasks_and_nothing_else_when_they_find_nothing() -> (
    None
):
    lenses = [reports() for _ in LENS_REVIEWERS]
    session = shipped(claims_done, *lenses)
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert shown(board(events)) == [(CODER, "manual", None, "completed"), *LENS_TASKS]
    assert all(t.queued_as == "review" for t in board(events)[1:])


LONG_DIFF = "+ a changed line\n" * (MAX_DIFF_CHARACTERS // 10)


class LongDiffTree(FakeTree):
    async def show(self, commits: Sequence[str]) -> str:
        await super().show(commits)
        return LONG_DIFF


def record_brief(briefs: list[str]) -> Script:
    """A lens that records the task it was given in ``briefs``, then claims done, finding
    nothing."""

    async def look(call: Call) -> TurnEndReason:
        briefs.append((await call("get_task")).text)
        await call("complete_task", summary="0 findings")
        return "completed"

    return look


def find_diff_quotes(events: list[Event], store: FakeStore) -> list[str]:
    boards = [e.model_dump_json() for e in events if isinstance(e, TaskListChanged | Snapshot)]
    records = [json.dumps(held_fields(record)) for record in store.saved]
    return [text for text in [*boards, *records] if "a changed line" in text]


def quotes_trimmed_diff(brief: str) -> bool:
    mark = "\n… (diff trimmed)"
    trimmed = f"{LONG_DIFF[: MAX_DIFF_CHARACTERS - len(mark)]}{mark}\n\nWhen you have finished"
    return trimmed in brief and DIFF_HELD not in brief


async def test_a_lens_tasks_stored_prompt_holds_no_diff_but_its_agent_is_given_it_trimmed() -> None:
    briefs: list[str] = []
    store = FakeStore()
    lenses = [record_brief(briefs) for _ in LENS_REVIEWERS]
    session = shipped(claims_done, *lenses, tree=LongDiffTree(changes=CODE), store=store)
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert [t.task.prompt.endswith(DIFF_HELD) for t in board(events)[1:]] == [True] * 6
    assert any(isinstance(e, TaskListChanged) for e in events)
    assert find_diff_quotes(events, store) == []
    assert [quotes_trimmed_diff(brief) for brief in briefs] == [True] * len(LENS_REVIEWERS)


async def test_a_lens_finding_queues_one_merge_pass_that_files_into_the_reviews_batch() -> None:
    lenses = [
        reports(),
        reports(("Crash on empty input", "blocking")),
        reports(("No test for it", "normal")),
        *(reports() for _ in LENS_REVIEWERS[3:]),
    ]
    session = shipped(
        claims_done,
        *lenses,
        claims_done,
        verifies("F1"),
        reviewers=(files("Fix the crash", ["F1"], ["F2"]),),
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert shown(board(events)) == [
        (CODER, "manual", None, "completed"),
        *LENS_TASKS,
        (REVIEWER, "merge-pass", None, "completed"),
        (CODER, "merge-pass", "batch-1", "completed"),
        (BUGS_REVIEWER, "bugs-review", None, "completed"),
    ]
    merge = board(events)[7].task.prompt
    assert merge.startswith("Merge the findings of the review of commit ")
    assert "You may file at most 5 tasks." in merge
    assert f"F1 · {BUGS_REVIEWER} · blocking: Crash on empty input" in merge
    assert "F2 · tests-reviewer · normal: No test for it" in merge
    assert board(events)[8].task.prompt.startswith("Fix the crash")


async def merge_prompt(tree: FakeTree, task: str) -> str:
    lenses = lenses_finding(bugs=("Crash on empty input", "blocking"))
    session = shipped(claims_done, *lenses, reviewers=(dismisses("F1"),), tree=tree)
    await start(session, task)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()
    merge = board(events)[7]
    assert (merge.task.role, merge.status) == (REVIEWER, "completed")
    return merge.task.prompt


async def test_the_merge_pass_is_given_the_reviewed_commits_message_with_its_plan_line() -> None:
    merge = await merge_prompt(FakeTree(changes=CODE), "Plan: docs/x.md\n\nRead the flag.")
    assert "Reviewed commit c1:\n" in merge
    assert "\n    Plan: docs/x.md\n" in merge
    assert "\n    Read the flag." in merge


async def test_the_merge_pass_runs_without_messages_git_cannot_show() -> None:
    tree = FakeTree(changes=CODE)
    tree.failures["messages"] = TreeFailed("git show failed: bad object c1")
    merge = await merge_prompt(tree, "Plan: docs/x.md\n\nRead the flag.")
    assert "Reviewed commit" not in merge and "Plan: docs/x.md" not in merge
    assert "F1 · bugs-reviewer · blocking: Crash on empty input" in merge


async def test_the_bugs_reviewer_may_report_a_blocking_finding_and_the_fit_reviewer_may_not() -> (
    None
):
    fit: list[Reply] = []
    bugs: list[Reply] = []
    lenses = [
        reports(("Missing the flag", "blocking"), replies=fit),
        reports(("Crash on empty input", "blocking"), replies=bugs),
        *(reports() for _ in LENS_REVIEWERS[2:]),
    ]
    session = shipped(claims_done, *lenses, claims_done, reviewers=(files("Fix it", ["F1"], []),))
    await start(session)
    await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert [(r.text, r.is_error) for r in fit] == [(BLOCKING_REFUSED, True)]
    assert [(r.text, r.is_error) for r in bugs] == [("Recorded as F1.", False)]


def dismisses(*findings: str) -> Script:

    async def merge(call: Call) -> TurnEndReason:
        await call("get_task")
        for finding in findings:
            await call("dismiss_finding", finding=finding, reason="Fixed already.")
        await call("complete_task", summary="Nothing to file")
        return "completed"

    return merge


def watching(store: FakeStore, seen: list[LaneSnapshot], script: Script) -> Script:
    """A task that notes the review state last saved in ``store`` in ``seen`` as it starts,
    then plays ``script``."""

    async def watch(call: Call) -> TurnEndReason:
        reviews = store.last.reviews
        assert reviews is not None
        seen.append(reviews)
        return await script(call)

    return watch


def lenses_finding(**found: tuple[str, str]) -> list[Script]:
    return [
        reports(found[lens]) if lens in found else reports()
        for lens in (role.removesuffix("-reviewer") for role in LENS_REVIEWERS)
    ]


TWO_ROUNDS = ReviewLimits(rounds=2)
"""Limits under which a batch of round 1 is reviewed, and one of round 2 isn't."""


def batch_lenses(events: list[Any]) -> list[tuple[str, str, str | None, TaskStatus]]:
    return shown(board(events))[9:]


async def test_a_batch_fixing_fit_and_bugs_findings_is_reviewed_by_fit_bugs_and_tests() -> None:
    store, seen = FakeStore(), list[LaneSnapshot]()
    session = shipped(
        claims_done,
        *lenses_finding(fit=("Missing the flag", "normal"), bugs=("Crash on empty", "blocking")),
        claims_done,
        watching(store, seen, reports(("Flag still unread", "normal"))),
        reports(),
        reports(),
        reviewers=(files("Fix the flag and crash", ["F1", "F2"], []), dismisses("F1")),
        review_limits=TWO_ROUNDS,
        store=store,
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert shown(board(events))[8] == (CODER, "merge-pass", "batch-1", "completed")
    assert batch_lenses(events) == [
        ("fit-reviewer", "fit-review", None, "completed"),
        (BUGS_REVIEWER, "bugs-review", None, "completed"),
        ("tests-reviewer", "tests-review", None, "completed"),
        (REVIEWER, "merge-pass", None, "completed"),
    ]
    assert board(events)[12].task.prompt.startswith(
        "Merge the findings of the review of the 1 commits made for review batch-1"
    )
    [during] = seen
    assert list(during.groups) == ["batch-1", "batch-2"]
    assert store.last.reviews is not None
    assert (store.last.reviews.groups, store.last.reviews.severities) == ({}, {})


async def test_a_batch_fixing_only_a_tests_finding_is_reviewed_by_bugs_and_tests() -> None:
    session = shipped(
        claims_done,
        *lenses_finding(tests=("No test for it", "normal")),
        claims_done,
        reports(),
        reports(),
        reviewers=(files("Add a test", ["F1"], []),),
        review_limits=TWO_ROUNDS,
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert batch_lenses(events) == [
        (BUGS_REVIEWER, "bugs-review", None, "completed"),
        ("tests-reviewer", "tests-review", None, "completed"),
    ]


async def test_a_fix_in_the_batch_carries_the_findings_of_the_task_it_fixes() -> None:
    session = shipped(
        claims_done,
        *lenses_finding(fit=("Missing the flag", "normal")),
        keeps_claiming,
        claims_done,
        reports(),
        reports(),
        reports(),
        reviewers=(files("Read the flag", ["F1"], []),),
        review_limits=TWO_ROUNDS,
        verification=verified(Steps(True, False, False, True, True)),
        limits=Limits(max_attempts=1),
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    fix = board(events)[9]
    assert (fix.batch, fix.fixes) == ("batch-1", board(events)[8].id)
    assert shown(board(events))[10:] == [
        ("fit-reviewer", "fit-review", None, "completed"),
        (BUGS_REVIEWER, "bugs-review", None, "completed"),
        ("tests-reviewer", "tests-review", None, "completed"),
    ]


async def test_a_batch_at_the_last_round_gets_only_its_lenss_verdict_check_and_pauses_review() -> (
    None
):
    session = shipped(
        claims_done,
        *lenses_finding(fit=("Missing the flag", "normal")),
        claims_done,
        verifies("F1"),
        reviewers=(files("Read the flag", ["F1"], []),),
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert batch_lenses(events) == [("fit-reviewer", "fit-review", None, "completed")]
    assert pause_notice(1) in messages(Notice, events)
    assert [e for e in events if isinstance(e, ReviewStatus)][-1].paused


def job(commit: str) -> ReviewJob:
    return ReviewJob(commits=(commit,), round=0, kind=CommitReview(reviewed=("1",)))


def review(task_id: str, status: TaskStatus) -> TaskState:
    task = TaskSpec(prompt=f"Review commit {task_id}.", role=REVIEWER)
    return TaskState(id=task_id, task=task, status=status, origin="review", queued_as="review")


def saved_before_lenses() -> SessionRecord:
    reviews = LaneSnapshot(
        planner=PlannerSnapshot(
            next_batch=4,
            batches={
                "batch-1": BatchSnapshot(round=1, cap=5),
                "batch-2": BatchSnapshot(round=1, cap=5),
            },
        ),
        jobs={"2": job("2222222abc"), "3": job("3333333abc")},
        batches={"2": "batch-1", "3": "batch-2"},
    )
    coder = TaskState(id="1", task=TaskSpec(prompt="Make it faster."), status="completed")
    cancelled = review("2", "cancelled").model_copy(update={"reason": QUEUED_BEFORE_LENSES})
    tasks = (coder, cancelled, review("3", "running"), review("4", "completed"))
    return saved("old", *tasks, reviews=reviews)


async def test_an_older_session_without_reviews_waiting_gives_no_notice() -> None:
    record = saved_before_lenses()
    finished = tuple(
        t.model_copy(update={"status": "completed", "reason": ""}) for t in record.tasks
    )
    store = store_with(record.model_copy(update={"tasks": finished}))
    session, _ = switching(store)
    events = await opened(session, ActivateSession(session="old"))
    await session.close()

    assert messages(Notice, events) == [NO_STEPS_NOTE, 'Resumed "old" (last active Oct 16 18:02)']


async def test_with_a_project_reviewer_of_its_own_the_landing_queues_it_alone() -> None:
    own = SHIPPED_TRIGGERS[LENS_TRIGGERS[0]].model_copy(
        update={"role": REVIEWER, "prompt": "Review {commit}.\n\n{diff}"}
    )
    session = shipped(
        claims_done,
        reviewers=(claims_done,),
        triggers={**SHIPPED_TRIGGERS, **LENSES_OFF, "mine": own},
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert shown(board(events)) == [
        (CODER, "manual", None, "completed"),
        (REVIEWER, "mine", None, "completed"),
    ]


async def test_with_the_lens_triggers_disabled_and_none_of_its_own_nothing_is_reviewed() -> None:
    session = shipped(claims_done, triggers={**SHIPPED_TRIGGERS, **LENSES_OFF})
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert shown(board(events)) == [(CODER, "manual", None, "completed")]


CONCERN = "retries aren't bounded"


async def test_a_coders_concern_is_in_the_prompt_of_each_lens_review_of_its_commit() -> None:
    lenses = [reports() for _ in LENS_REVIEWERS]
    session = shipped(
        partial(claims_done, summary=f"Add the widget\nConcern: {CONCERN}"),
        *lenses,
        reviewers=(dismisses("F1"),),
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    *reviews, merge = board(events)[1:]
    assert shown(tuple(reviews)) == LENS_TASKS
    assert [f"{CONCERNS_HEADING}\n- Task 1: {CONCERN}" in t.task.prompt for t in reviews] == [
        True
    ] * len(LENS_REVIEWERS)
    assert (merge.task.role, merge.origin, merge.status) == (REVIEWER, "merge-pass", "completed")
    assert f"F1 · coder · normal: {CONCERN}" in merge.task.prompt


async def test_a_summary_without_a_concern_gives_the_lens_prompts_no_concerns() -> None:
    lenses = [reports() for _ in LENS_REVIEWERS]
    session = shipped(partial(claims_done, summary="Add the widget"), *lenses)
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    reviews = board(events)[1:]
    assert shown(reviews) == LENS_TASKS
    assert [CONCERNS_HEADING in t.task.prompt for t in reviews] == [False] * len(LENS_REVIEWERS)
    assert all("\n\n\n" not in t.task.prompt for t in reviews)


async def test_a_fix_batchs_review_lists_its_own_tasks_concerns_not_the_fixed_tasks() -> None:
    session = shipped(
        partial(claims_done, summary=f"Add the widget\nConcern: {CONCERN}"),
        *lenses_finding(tests=("No test for it", "normal")),
        partial(claims_done, summary="Add a test\nConcern: the fixture is shared"),
        reports(),
        reports(),
        reviewers=(files("Add a test", ["F2"], ["F1"]), dismisses("F1")),
        review_limits=TWO_ROUNDS,
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    fix = board(events)[8]
    assert (fix.id, fix.batch) == ("9", "batch-1")
    *prompts, merge = [t.task.prompt for t in board(events)[9:]]
    assert len(prompts) == 2
    assert all("- Task 9: the fixture is shared" in prompt for prompt in prompts)
    assert "F1 · coder · normal: the fixture is shared" in merge
    assert not any(CONCERN in prompt for prompt in (*prompts, merge))
