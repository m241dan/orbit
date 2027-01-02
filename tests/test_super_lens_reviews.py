import asyncio
from dataclasses import replace
from typing import Any

from orbit.agent.application.ports import Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.endings import QUEUED_FOR_RETIRED_ROLE
from orbit.agent.domain.finding_verdicts import OWN_FINDINGS_HEADING
from orbit.agent.domain.reviews import (
    ReviewLimits,
)
from orbit.agent.domain.sessions import SessionRecord
from orbit.protocol import (
    BUGS_REVIEWER,
    CODER,
    DRIFT_REVIEWER,
    REVIEWER,
    SCALING_REVIEWER,
    STYLE_REVIEWER,
    SUPER_LENS_REVIEWERS,
    SUPER_REVIEW,
    TESTS_REVIEWER,
    ActivateSession,
    AgentStarted,
    FireTrigger,
    Notice,
    Snapshot,
    TaskSpec,
    TaskState,
    TaskStatus,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROLES,
    SHIPPED_TRIGGERS,
    Call,
    FakeTree,
    Script,
    board,
    claims_done,
    files,
    last_of,
    reports,
    send,
    session_for,
    settle,
    verifies,
)
from tests.session_builders import messages, opened, saved, store_with, switching
from tests.task_rows_helpers import reread

SUPER_TASKS = [(role, SUPER_REVIEW, None, "completed") for role in SUPER_LENS_REVIEWERS]

ONE_AT_A_TIME = ReviewLimits(slots=1)
"""One review at a time, so the lenses play their scripts in the order they're queued."""

ONE_ROUND = replace(ONE_AT_A_TIME, rounds=1)
"""Review paused after round 1, so a super review's batch gets only a verdict-only check."""


def shipped(*scripts: Script, reviewers: tuple[Script, ...] = (), **options: Any) -> WorkspaceHost:
    session, _, _ = session_for(
        *scripts,
        reviewers=reviewers,
        tree=FakeTree(changes=("src/x.py",)),
        review=True,
        triggers=SHIPPED_TRIGGERS,
        **options,
    )
    return session


def shown(tasks: tuple[TaskState, ...]) -> list[tuple[str, str, str | None, TaskStatus]]:
    return [(t.task.role, t.origin, t.batch, t.status) for t in tasks]


async def super_reviewed(session: WorkspaceHost) -> tuple[TaskState, ...]:
    """The board once the super review fired by hand in ``session``, and all it led to, have
    run; the session is closed after."""
    await send(session, FireTrigger(trigger=SUPER_REVIEW))
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()
    return board(events)


async def test_ctrl_g_queues_the_three_lenses_whose_findings_one_merge_pass_files() -> None:
    session = shipped(
        reports(("Naming drifted", "normal")),
        reports(("Two copies of the parser", "normal")),
        claims_done,
        claims_done,
        verifies("F2"),
        reviewers=(files("Share the parser", ["F2"], ["F1"]),),
        review_limits=ONE_ROUND,
    )
    tasks = await super_reviewed(session)

    assert shown(tasks) == [
        *SUPER_TASKS,
        (REVIEWER, "super-merge-pass", None, "completed"),
        (CODER, "super-merge-pass", "batch-1", "completed"),
        (DRIFT_REVIEWER, "super-fix-review", None, "completed"),
    ]
    assert {t.queued_as for t in tasks[:3]} == {"review"}
    assert len({t.task.prompt for t in tasks[:3]}) == 1
    merge = tasks[3].task.prompt
    assert merge.startswith("Merge the findings of the super review at base")
    assert "You may file at most 10 tasks." in merge
    assert f"F1 · {STYLE_REVIEWER} · normal: Naming drifted" in merge
    assert f"F2 · {DRIFT_REVIEWER} · normal: Two copies of the parser" in merge


async def test_the_merge_pass_shows_under_super_review_but_the_coder_it_files_doesnt() -> None:
    session = shipped(
        reports(("Naming drifted", "normal")),
        claims_done,
        claims_done,
        claims_done,
        verifies("F1"),
        reviewers=(files("Rename it", ["F1"], []),),
        review_limits=ONE_ROUND,
    )
    await send(session, FireTrigger(trigger=SUPER_REVIEW))
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    tabs = [(e.role, e.tab) for e in events if isinstance(e, AgentStarted)]
    assert tabs[3:] == [(REVIEWER, "super-review"), (CODER, None), (STYLE_REVIEWER, "review")]


async def test_with_the_drift_reviewer_disabled_a_super_review_queues_two_tasks() -> None:
    roles = {**ROLES, DRIFT_REVIEWER: ROLES[DRIFT_REVIEWER].model_copy(update={"enabled": False})}
    session = shipped(claims_done, claims_done, roles=roles)
    tasks = await super_reviewed(session)

    assert [t.task.role for t in tasks] == [STYLE_REVIEWER, SCALING_REVIEWER]


PARSER = ("Two copies of the parser", "normal")
SHARED = "It reads one parser now."


def judges_after_a_refusal(briefs: list[str], replies: list[Reply]) -> Script:
    """A lens noting its brief in ``briefs``, claiming done, giving F1 a resolved verdict and
    claiming done again, each reply noted in ``replies``."""

    async def judge(call: Call) -> TurnEndReason:
        briefs.append((await call("get_task")).text)
        replies.append(await call("complete_task", summary="Too soon"))
        replies.append(await call("verify_finding", id="F1", verdict="resolved", note=SHARED))
        replies.append(await call("complete_task", summary="Judged"))
        return "completed"

    return judge


def drift_fixed(drift_fix_review: Script) -> WorkspaceHost:
    """A session whose super review's drift lens finds the parser's copies, which one fix task
    files, and whose batch's drift review plays ``drift_fix_review``."""
    return shipped(
        claims_done,
        reports(PARSER),
        claims_done,
        claims_done,
        claims_done,
        claims_done,
        drift_fix_review,
        reviewers=(files("Share the parser", ["F1"], []),),
        review_limits=ONE_AT_A_TIME,
    )


async def test_a_batch_filed_from_a_drift_finding_is_reviewed_by_drift_bugs_and_tests() -> None:
    briefs: list[str] = []
    session = drift_fixed(judges_after_a_refusal(briefs, []))
    tasks = await super_reviewed(session)

    assert shown(tasks) == [
        *SUPER_TASKS,
        (REVIEWER, "super-merge-pass", None, "completed"),
        (CODER, "super-merge-pass", "batch-1", "completed"),
        (BUGS_REVIEWER, "bugs-review", None, "completed"),
        (TESTS_REVIEWER, "tests-review", None, "completed"),
        (DRIFT_REVIEWER, "super-fix-review", None, "completed"),
    ]
    fix_review = tasks[-1].task.prompt
    assert fix_review.startswith("Review the 1 commits made for review batch-1")
    [brief] = briefs
    assert OWN_FINDINGS_HEADING in brief


async def test_the_drift_lens_cant_complete_its_fix_review_until_it_judges_its_finding() -> None:
    briefs: list[str] = []
    replies: list[Reply] = []
    session = drift_fixed(judges_after_a_refusal(briefs, replies))
    tasks = await super_reviewed(session)

    [brief] = briefs
    own = brief.split(OWN_FINDINGS_HEADING, 1)[1]
    assert "Two copies of the parser" in own
    assert "Proof: none; proving didn't run for it." in own
    refused, recorded, completed = replies
    assert refused.is_error
    assert refused.text.startswith("Give each of your findings a verdict first: F1 has none.")
    assert (recorded.text, recorded.is_error) == ("Recorded: F1 is verified.", False)
    assert not completed.is_error
    assert [(f.id, f.outcome, f.reason) for f in tasks[1].findings] == [("F1", "verified", SHARED)]


def super_review(task_id: str, status: TaskStatus, reason: str) -> TaskState:
    return TaskState(
        id=task_id,
        task=TaskSpec(prompt="Super review of the codebase at 5555555", role="super-reviewer"),
        status=status,
        reason=reason,
        origin=SUPER_REVIEW,
    )


def saved_with_super_reviews_finished() -> SessionRecord:
    return saved(
        "old",
        super_review("1", "completed", "Done"),
        super_review("2", "cancelled", QUEUED_FOR_RETIRED_ROLE),
    )


async def test_a_saved_session_with_finished_super_reviewer_tasks_shows_their_endings() -> None:
    record = reread(saved_with_super_reviews_finished())
    assert isinstance(record, SessionRecord)
    store = store_with(record)
    session, _ = switching(store)
    events = await opened(session, ActivateSession(session="old"))
    await session.close()

    tasks = last_of(Snapshot, events).tasks
    assert [(t.id, t.status, t.reason) for t in tasks] == [
        ("1", "completed", "Done"),
        ("2", "cancelled", QUEUED_FOR_RETIRED_ROLE),
    ]
    assert messages(Notice, events)[2:] == []
