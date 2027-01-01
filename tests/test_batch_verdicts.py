import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.application.ports import Reply
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.agent_task import NO_VERDICTS
from orbit.agent.domain.appeals import Appeal, AppealBook
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.finding_verdicts import NOT_JUDGING, OWN_FINDINGS_HEADING, Verdict
from orbit.agent.domain.proofs import Proof, word_review_proofs_unread
from orbit.agent.domain.reviews import (
    DIFF_HELD,
    VERDICT_CHECK_REFUSED,
    BatchReview,
    FindingReport,
    LaneSnapshot,
    PlannerSnapshot,
    ReviewGroup,
    ReviewJob,
    ReviewLimits,
    ReviewPlanner,
    pause_notice,
)
from orbit.execution import ignore_awaited
from orbit.protocol import (
    BUGS_REVIEWER,
    FIT_REVIEWER,
    LENS_REVIEWERS,
    REVIEWER,
    TESTS_REVIEWER,
    AddTask,
    Event,
    Notice,
    RunTasks,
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
    board,
    board_of,
    claims_done,
    desk_for,
    files,
    lane_of,
    reports,
    review_hooks_for,
    send,
    session_for,
    settle,
    start,
    suggests,
)
from tests.telemetry_helpers import Traced

TWO_ROUNDS = ReviewLimits(rounds=2, slots=1)
"""A batch of round 1 is reviewed, one review at a time, so lenses play scripts in queue order."""

CRASH = ("Crash on empty input", "normal")
TEST_FILE = "spec/bug-regression/test_parse.py"
NOTE = "Only the test's input is handled; a blank line still crashes."


def judges(briefs: list[str], replies: list[Reply], *verdicts: dict[str, str]) -> Script:
    """A lens noting its brief in ``briefs``, giving ``verdicts`` and claiming done, each reply
    noted in ``replies``."""

    async def judge(call: Call) -> TurnEndReason:
        briefs.append((await call("get_task")).text)
        for verdict in verdicts:
            replies.append(await call("verify_finding", **verdict))
        replies.append(await call("complete_task", summary="Judged"))
        return "completed"

    return judge


def merges(briefs: list[str], *dismissed: str) -> Script:
    async def merge(call: Call) -> TurnEndReason:
        briefs.append((await call("get_task")).text)
        for finding in dismissed:
            await call("dismiss_finding", finding=finding, reason="Out of scope.")
        await call("complete_task", summary="Merged")
        return "completed"

    return merge


def lenses_finding(**found: tuple[str, str]) -> list[Script]:
    return [
        reports(found[lens]) if lens in found else reports()
        for lens in (role.removesuffix("-reviewer") for role in LENS_REVIEWERS)
    ]


def verdict(finding: str, given: str, note: str = "It checks the length first.") -> dict[str, str]:
    return {"id": finding, "verdict": given, "note": note}


def batch_session(
    batch_lenses: list[Script],
    found: dict[str, tuple[str, str]] | None = None,
    merge_passes: tuple[Script, ...] = (),
    **options: Any,
) -> WorkspaceHost:
    """A session whose first task's commit review finds ``found``, bugs's crash by default, which
    one fix task files, and whose batch review plays ``batch_lenses`` and ``merge_passes``."""
    scripts = [claims_done, *lenses_finding(**(found or {"bugs": CRASH})), claims_done]
    session, _, _ = session_for(
        *scripts,
        *batch_lenses,
        reviewers=(files("Fix the crash", ["F1"], []), *merge_passes),
        review=True,
        triggers=SHIPPED_TRIGGERS,
        review_limits=TWO_ROUNDS,
        tree=FakeTree(changes=("src/x.py",)),
        **options,
    )
    return session


async def run_to_end(session: WorkspaceHost) -> tuple[TaskState, ...]:
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()
    return board(events)


def batch_tasks(tasks: tuple[TaskState, ...]) -> list[tuple[str, str, TaskStatus]]:
    return [(t.task.role, t.origin, t.status) for t in tasks[9:]]


def outcomes(state: TaskState) -> list[tuple[str, str, str | None]]:
    return [(f.id, f.outcome, f.reason) for f in state.findings]


async def test_the_lens_that_raised_a_fixed_finding_is_briefed_on_it_and_the_others_arent() -> None:
    briefs: list[str] = []
    replies: list[Reply] = []
    session = batch_session(
        [judges(briefs, replies, verdict("F1", "resolved")), judges(briefs, replies)]
    )
    tasks = await run_to_end(session)

    assert batch_tasks(tasks) == [
        (BUGS_REVIEWER, "bugs-review", "completed"),
        (TESTS_REVIEWER, "tests-review", "completed"),
    ]
    bugs, tests = briefs
    own = bugs.split(OWN_FINDINGS_HEADING, 1)[1]
    assert own.startswith(
        "\n\nF1 · normal · other: Crash on empty input\nWhy.\n"
        "Proof: none; proving didn't run for it."
    )
    assert OWN_FINDINGS_HEADING not in tests
    assert "Crash on empty input" not in tests


async def test_a_resolved_verdict_makes_the_finding_verified_and_queues_no_merge_pass() -> None:
    replies: list[Reply] = []
    session = batch_session([judges([], replies, verdict("F1", "resolved")), judges([], [])])
    tasks = await run_to_end(session)

    assert [reply.text for reply in replies] == ["Recorded: F1 is verified.", replies[1].text]
    assert not replies[1].is_error
    assert outcomes(tasks[2]) == [("F1", "verified", "It checks the length first.")]
    assert [t.task.role for t in tasks].count(REVIEWER) == 1


async def test_an_unresolved_verdict_reopens_the_finding_for_the_batchs_merge_pass() -> None:
    merged: list[str] = []
    session = batch_session(
        [judges([], [], verdict("F1", "unresolved", NOTE)), judges([], [])],
        merge_passes=(merges(merged, "F1"),),
    )
    tasks = await run_to_end(session)

    assert outcomes(tasks[2]) == [("F1", "reopened", NOTE)]
    assert batch_tasks(tasks)[-1] == (REVIEWER, "merge-pass", "completed")
    [brief] = merged
    assert f"F1 · {BUGS_REVIEWER} · normal: Reopened: Crash on empty input" in brief
    assert f"{NOTE}\n\nWhy." in brief
    assert outcomes(tasks[9]) == [("F1", "dismissed", "Out of scope.")]


def tries_completing_first(replies: list[Reply]) -> Script:
    async def judge(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append(await call("complete_task", summary="Too soon"))
        replies.append(await call("verify_finding", **verdict("F9", "resolved")))
        replies.append(await call("verify_finding", **verdict("F1", "resolved", " ")))
        replies.append(await call("verify_finding", **verdict("F1", "resolved")))
        replies.append(await call("verify_finding", **verdict("F1", "unresolved")))
        replies.append(await call("complete_task", summary="Judged"))
        return "completed"

    return judge


async def test_the_lens_cant_complete_until_its_finding_has_one_verdict() -> None:
    replies: list[Reply] = []
    tests_replies: list[Reply] = []
    session = batch_session(
        [tries_completing_first(replies), judges([], tests_replies, verdict("F1", "resolved"))]
    )
    tasks = await run_to_end(session)

    assert [(reply.text, reply.is_error) for reply in replies[:5]] == [
        (
            "Give each of your findings a verdict first: F1 has none. Call verify_finding for"
            " each.",
            True,
        ),
        ("F9 isn't one of your findings this batch fixes.", True),
        ("verify_finding needs a note saying why.", True),
        ("Recorded: F1 is verified.", False),
        ("F1 already has a verdict.", True),
    ]
    assert not replies[5].is_error
    assert outcomes(tasks[2]) == [("F1", "verified", "It checks the length first.")]
    assert (tests_replies[0].text, tests_replies[0].is_error) == (NOT_JUDGING, True)


def judges_in_a_commit_review(replies: list[Reply]) -> Script:
    async def judge(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append(await call("verify_finding", **verdict("F1", "resolved")))
        await call("report_finding", title="Crash", body="Why.", severity="normal", kind="other")
        await call("complete_task", summary="Reported")
        return "completed"

    return judge


async def test_a_commit_reviews_verdict_is_refused() -> None:
    replies: list[Reply] = []
    scripts = [claims_done, claims_done, judges_in_a_commit_review(replies), *[claims_done] * 4]
    session, _, _ = session_for(
        *scripts,
        reviewers=(merges([], "F1"),),
        review=True,
        triggers=SHIPPED_TRIGGERS,
        review_limits=ReviewLimits(rounds=1, slots=1),
        tree=FakeTree(changes=("src/x.py",)),
    )
    await run_to_end(session)

    assert [(reply.text, reply.is_error) for reply in replies] == [(NOT_JUDGING, True)]


async def test_the_fit_lens_gives_a_verdict_on_its_own_unproven_finding() -> None:
    briefs: list[str] = []
    replies: list[Reply] = []
    session = batch_session(
        [
            judges(briefs, replies, verdict("F1", "resolved")),
            judges([], []),
            judges([], []),
        ],
        found={"fit": ("Missing the flag", "normal")},
    )
    tasks = await run_to_end(session)

    assert batch_tasks(tasks) == [
        (FIT_REVIEWER, "fit-review", "completed"),
        (BUGS_REVIEWER, "bugs-review", "completed"),
        (TESTS_REVIEWER, "tests-review", "completed"),
    ]
    assert "F1 · normal · other: Missing the flag" in briefs[0]
    assert replies[0].text == "Recorded: F1 is verified."
    assert outcomes(tasks[1]) == [("F1", "verified", "It checks the length first.")]


PROOF = Proof(
    session_id="session-1",
    batch="batch-1",
    finding="F1",
    commit="1a2b3c4d5e",
    kind="test",
    files={TEST_FILE: "def test_parse():\n    assert parse('') == []\n"},
    command=("uv", "run", "pytest", TEST_FILE),
    place=None,
    note="It fails on main.",
    output="1 failed",
    at=datetime(2026, 12, 27, 9, 0, tzinfo=UTC),
    state="landed",
)

APPEAL = Appeal(
    id="A1",
    task="9",
    test=TEST_FILE,
    kind="behaviour",
    reason="Empty input should give None.",
    state="answered",
    verdict="keep",
    note="Callers expect a list.",
    answered_by="planner",
)


def appeals_then_claims(hosts: list[WorkspaceHost]) -> Script:
    async def code(call: Call) -> TurnEndReason:
        hosts[0]._appeals.restore(AppealBook((APPEAL,), 1))
        return await claims_done(call)

    return code


async def test_a_lens_is_briefed_with_its_findings_stored_proof_and_its_appeal() -> None:
    store = FakeStore()
    await store.save_proof(PROOF)
    hosts: list[WorkspaceHost] = []
    briefs: list[str] = []
    scripts = [claims_done, *lenses_finding(bugs=CRASH), appeals_then_claims(hosts)]
    session, _, _ = session_for(
        *scripts,
        judges(briefs, [], verdict("F1", "resolved")),
        judges([], []),
        reviewers=(files("Fix the crash", ["F1"], []),),
        review=True,
        triggers=SHIPPED_TRIGGERS,
        review_limits=TWO_ROUNDS,
        tree=FakeTree(changes=("src/x.py",)),
        store=store,
    )
    hosts.append(session)
    await run_to_end(session)

    assert (
        f"Command: uv run pytest {TEST_FILE}\n"
        f"Files: {TEST_FILE}\n"
        "Last run: passed as its fix landed.\n"
        f"Appeal A1 (behaviour) of {TEST_FILE}: Empty input should give None.\n"
        "Answer: keep: Callers expect a list."
    ) in briefs[0]


async def test_proofs_that_cant_be_read_leave_the_lens_briefed_without_them() -> None:
    store = FakeStore()
    await store.save_proof(PROOF)
    store.proofs_read_failure = "disk I/O error"
    briefs: list[str] = []
    session = batch_session(
        [judges(briefs, [], verdict("F1", "resolved")), judges([], [])], store=store
    )
    await run_to_end(session)

    assert "F1 · normal · other: Crash on empty input" in briefs[0]
    assert "Command:" not in briefs[0]


async def test_proofs_that_cant_be_read_are_recorded_as_a_span_error_with_the_reason() -> None:
    store = FakeStore()
    await store.save_proof(PROOF)
    store.proofs_read_failure = "disk I/O error"
    traced = Traced()
    session = batch_session(
        [judges([], [], verdict("F1", "resolved")), judges([], [])],
        store=store,
        telemetry=traced.telemetry,
    )
    await run_to_end(session)
    traced.close()

    reason = word_review_proofs_unread("disk I/O error")
    errors = [span.status.description for span in traced.exporter.get_finished_spans()]
    assert reason in errors
    assert store.proof_reads.count("newest") == 1


async def test_a_lens_is_briefed_from_only_the_newest_proofs_of_its_findings() -> None:
    store = FakeStore()
    await store.save_proof(replace(PROOF, command=("make", "older")))
    await store.save_proof(PROOF)
    briefs: list[str] = []
    session = batch_session(
        [judges(briefs, [], verdict("F1", "resolved")), judges([], [])], store=store
    )
    await run_to_end(session)

    assert f"Command: uv run pytest {TEST_FILE}" in briefs[0]
    assert "make older" not in briefs[0]
    assert "newest" in store.proof_reads


async def test_a_verdict_from_a_task_of_no_review_is_refused() -> None:
    session = batch_session([])
    reply = await lane_of(session).verify("9", Verdict("F1", "resolved", "It checks."))
    await session.close()

    assert reply == Reply(NOT_JUDGING, is_error=True)


async def test_a_verdict_is_refused_while_reviews_are_off() -> None:
    replies: list[Reply] = []
    session, _, _ = session_for(judges([], replies, verdict("F1", "resolved")))
    await send(session, AddTask(task=TaskSpec(prompt="Judge.", role=BUGS_REVIEWER)))
    await send(session, RunTasks())
    await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert replies[0] == Reply(NO_VERDICTS, is_error=True)


async def test_a_lane_whose_session_wired_no_appeals_knows_of_none() -> None:
    tasks = Tasks(TaskBoard(), ignore_awaited)
    desk = desk_for(ignore_awaited, tree=FakeTree())
    lane = ReviewLane(desk, tasks, ReviewPlanner(ReviewLimits()), review_hooks_for(desk, tasks))
    assert lane.appeals() == ()


BLANK = ("Crash on a blank line", "normal")


def judges_and_reports(
    briefs: list[str], replies: list[Reply], found: tuple[str, str], *verdicts: dict[str, str]
) -> Script:
    """A lens noting its brief in ``briefs``, reporting ``found``, giving ``verdicts`` and claiming
    done, each reply noted in ``replies``."""

    async def judge(call: Call) -> TurnEndReason:
        briefs.append((await call("get_task")).text)
        title, severity = found
        replies.append(
            await call("report_finding", title=title, body="Why.", severity=severity, kind="other")
        )
        for given in verdicts:
            replies.append(await call("verify_finding", **given))
        replies.append(await call("complete_task", summary="Judged"))
        return "completed"

    return judge


def last_round_session(
    last_check: Script, merge_passes: tuple[Script, ...] = (), coders: tuple[Script, ...] = ()
) -> WorkspaceHost:
    """With two rounds: a commit review finds bugs's crash, whose fix's batch review finds bugs's
    blank line as F1, whose fix's batch, of round 2, is checked by ``last_check``; later merge
    passes play ``merge_passes`` and later tasks ``coders``."""
    session, _, _ = session_for(
        claims_done,
        *lenses_finding(bugs=CRASH),
        claims_done,
        judges_and_reports([], [], BLANK, verdict("F1", "resolved")),
        judges([], []),
        claims_done,
        last_check,
        *coders,
        reviewers=(
            files("Fix the crash", ["F1"], []),
            files("Fix the blank line", ["F1"], []),
            *merge_passes,
        ),
        review=True,
        triggers=SHIPPED_TRIGGERS,
        review_limits=TWO_ROUNDS,
        tree=FakeTree(changes=("src/x.py",)),
    )
    return session


def merges_filing(briefs: list[str], title: str) -> Script:
    async def merge(call: Call) -> TurnEndReason:
        briefs.append((await call("get_task")).text)
        await call("suggest_task", title=title, prompt="Fix it.", findings=["F1"])
        await call("complete_task", summary="Filed")
        return "completed"

    return merge


async def run_for_events(session: WorkspaceHost) -> list[Event]:
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()
    return events


def notices(events: list[Event]) -> list[str]:
    return [e.message for e in events if isinstance(e, Notice) and e.message != NO_STEPS_NOTE]


async def test_the_last_rounds_batch_gets_a_verdict_only_check_by_the_raising_lens_alone() -> None:
    briefs: list[str] = []
    replies: list[Reply] = []
    session = last_round_session(
        judges_and_reports(briefs, replies, ("Something new", "normal"), verdict("F1", "resolved"))
    )
    events = await run_for_events(session)
    tasks = board(events)

    assert [(t.task.role, t.origin, t.status) for t in tasks[13:]] == [
        (BUGS_REVIEWER, "bugs-review", "completed"),
    ]
    assert [(reply.text, reply.is_error) for reply in replies[:2]] == [
        (VERDICT_CHECK_REFUSED, True),
        ("Recorded: F1 is verified.", False),
    ]
    assert outcomes(tasks[9]) == [("F1", "verified", "It checks the length first.")]
    [brief] = briefs
    assert brief.startswith("Check the fixes of your findings in the 1 commit made for review")
    assert "F1 · normal · other: Crash on a blank line" in brief
    assert DIFF_HELD not in brief and "Tasks already queued" not in brief
    assert notices(events) == [pause_notice(2)]
    assert lane_of(session).status.paused


async def test_an_unresolved_verdict_at_the_last_round_is_merged_and_its_fix_isnt_reviewed() -> (
    None
):
    merged: list[str] = []
    session = last_round_session(
        judges([], [], verdict("F1", "unresolved", NOTE)),
        merge_passes=(merges_filing(merged, "Fix the blank line again"),),
        coders=(claims_done,),
    )
    events = await run_for_events(session)
    tasks = board(events)

    assert [(t.task.role, t.origin, t.status) for t in tasks[13:]] == [
        (BUGS_REVIEWER, "bugs-review", "completed"),
        (REVIEWER, "merge-pass", "completed"),
        ("coder", "merge-pass", "completed"),
    ]
    assert outcomes(tasks[9]) == [("F1", "reopened", NOTE)]
    assert "Reopened: Crash on a blank line" in merged[0]
    assert notices(events) == [pause_notice(2)]


async def test_a_last_round_batch_fixing_no_findings_pauses_with_nothing_queued() -> None:
    session, _, _ = session_for(
        claims_done,
        claims_done,
        claims_done,
        reviewers=(suggests("Add tests"), suggests("Tidy the tests")),
        review=True,
        tree=FakeTree(),
        review_limits=TWO_ROUNDS,
    )
    events = await run_for_events(session)

    assert [t.task.role for t in board(events)] == [
        "coder",
        REVIEWER,
        "coder",
        REVIEWER,
        "coder",
    ]
    assert notices(events) == [pause_notice(2)]


async def test_a_report_in_a_round_planned_verdict_only_is_refused_whatever_the_rounds_now() -> (
    None
):
    job = ReviewJob(("c2",), 1, BatchReview("batch-2", ("4",), scope="verdicts"))
    session, _, _ = session_for(tree=FakeTree(), review=True, review_limits=ReviewLimits(rounds=5))
    board_of(session).restore(
        (TaskState(id="5", task=TaskSpec(prompt="Check", role=BUGS_REVIEWER), status="running"),)
    )
    lane = lane_of(session)
    lane.load(
        LaneSnapshot(
            planner=PlannerSnapshot(next_batch=3),
            jobs={"5": job},
            batches={"5": "batch-2"},
            groups={"batch-2": ReviewGroup(job, ("5",))},
        )
    )
    reply = await lane.report("5", FindingReport("Something new", "Why.", "normal", "other"))
    await session.close()
    assert (reply.text, reply.is_error) == (VERDICT_CHECK_REFUSED, True)


def shift_rounds_once_planned(
    session: WorkspaceHost, monkeypatch: pytest.MonkeyPatch, planned: int, rounds: int
) -> None:
    """Plan batch reviews with ``planned`` review rounds, and make them ``rounds`` once the planner
    has planned one of round 2, before the lane queues its round."""
    planner = lane_of(session).planner
    planner.limits = replace(planner.limits, rounds=planned)
    plan = planner.landed

    def landed(state: TaskState, commit: str, concerns: Sequence[str]) -> ReviewJob | None:
        job = plan(state, commit, concerns)
        if job is not None and job.round == 2:
            planner.limits = replace(planner.limits, rounds=rounds)
        return job

    monkeypatch.setattr(planner, "landed", landed)


async def test_a_round_planned_verdict_only_queues_the_raising_lens_alone_whatever_the_rounds_now(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    briefs: list[str] = []
    session = last_round_session(judges(briefs, [], verdict("F1", "resolved")))
    shift_rounds_once_planned(session, monkeypatch, 2, 5)
    tasks = await run_to_end(session)

    assert [(t.task.role, t.origin) for t in tasks[13:]] == [(BUGS_REVIEWER, "bugs-review")]
    [brief] = briefs
    assert brief.startswith("Check the fixes of your findings in the 1 commit made for review")
    assert "F1 · normal · other: Crash on a blank line" in brief
    assert DIFF_HELD not in brief and "diff of" not in brief


async def test_a_round_planned_in_full_queues_every_guarded_lens_at_the_rounds_now_last(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    briefs: list[str] = []
    session = last_round_session(
        judges(briefs, [], verdict("F1", "resolved")), coders=(judges(briefs, []),)
    )
    shift_rounds_once_planned(session, monkeypatch, 5, 2)
    tasks = await run_to_end(session)

    assert [(t.task.role, t.origin) for t in tasks[13:]] == [
        (BUGS_REVIEWER, "bugs-review"),
        (TESTS_REVIEWER, "tests-review"),
    ]
    bugs, tests = briefs
    assert bugs.startswith("Review the 1 commits made for review batch-2")
    assert "F1 · normal · other: Crash on a blank line" in bugs
    assert tests.startswith("Review the 1 commits made for review batch-2")
    assert "diff of c3" in bugs and "diff of c3" in tests
