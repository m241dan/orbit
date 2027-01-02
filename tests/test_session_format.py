import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

import pytest

from orbit.agent.domain.appeals import Appeal
from orbit.agent.domain.depth_notes import DepthNotes, PlannerNotes
from orbit.agent.domain.habitat_waits import HabitatWait
from orbit.agent.domain.reviews import (
    MAX_ACCEPTED_TITLES,
    BatchReview,
    BatchSnapshot,
    CommitReview,
    Concern,
    Finding,
    KnowledgeReview,
    LaneSnapshot,
    OwnFinding,
    OwnReview,
    PlannerSnapshot,
    ProofCap,
    ProofState,
    ReviewGroup,
    ReviewJob,
    ReviewLimits,
    ReviewPlanner,
    ReviewScope,
    ReviewTemplate,
    SetReview,
    SuperReview,
)
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.scenario_runs import list_landed_tasks
from orbit.agent.domain.sessions import (
    SavedAutopilot,
    SavedConsultation,
    SavedConversation,
    SavedCopy,
    SavedParked,
    SavedWaiting,
    SessionRecord,
    Unreadable,
    load_planner_notes,
    parse_record,
    parse_tasks,
    record_json,
    task_json,
)
from orbit.protocol import (
    MISSED_USER_KIND,
    REOPENED_OUTCOME,
    TEST_PROOF,
    VERIFIED_OUTCOME,
    FindingKind,
    FindingState,
    ProvedFinding,
    Settings,
    TaskSpec,
    TaskState,
    Usage,
)
from tests.task_rows_helpers import reread

FIXTURES = Path(__file__).parent / "fixtures"

BUMP = (
    "The saved session format changed. Don't edit {fixture}: bump FORMAT_VERSION, change the "
    "older records still read where parse_record upgrades them if they need changing, and pin "
    "the new format with a fixture of its own and a test that the old fixture reads as it."
)

SESSION_V44 = FIXTURES / "session-v44.json"
SESSION_V45 = FIXTURES / "session-v45.json"
SESSION_V46 = FIXTURES / "session-v46.json"
SESSION_V47 = FIXTURES / "session-v47.json"
SESSION_V48 = FIXTURES / "session-v48.json"
SESSION_V49 = FIXTURES / "session-v49.json"
SESSION_V50 = FIXTURES / "session-v50.json"
SESSION_V51 = FIXTURES / "session-v51.json"
SESSION_V52 = FIXTURES / "session-v52.json"
SESSION_V53 = FIXTURES / "session-v53.json"
SESSION_V54 = FIXTURES / "session-v54.json"
SESSION_V55 = FIXTURES / "session-v55.json"
SESSION_V56 = FIXTURES / "session-v56.json"
SESSION_V57 = FIXTURES / "session-v57.json"
SESSION_V58 = FIXTURES / "session-v58.json"
SESSION_V59 = FIXTURES / "session-v59.json"
SESSION_V60 = FIXTURES / "session-v60.json"
SESSION_V61 = FIXTURES / "session-v61.json"
SESSION_V62 = FIXTURES / "session-v62.json"
SESSION_V63 = FIXTURES / "session-v63.json"
SESSION_V64 = FIXTURES / "session-v64.json"
SESSION_V65 = FIXTURES / "session-v65.json"
SESSION_V66 = FIXTURES / "session-v66.json"
SESSION_V67 = FIXTURES / "session-v67.json"
UNCHECKED = ("6",)

BOOKED_AT = "b7e2c41d9a"

PROOF_NOTE = "A test feeding parse() a file without a final newline fails on main."

PROOF_REASON = "The case can't happen."

APPEALS = (
    Appeal(
        id="A1",
        task="2",
        test="spec/bug-regression/test_parse.py",
        kind="behaviour",
        reason="The plan drops the trailing-newline rule.",
        state="answered",
        verdict="remove",
        note="The plan no longer wants it.",
        answered_by="planner",
        agreed={"spec/bug-regression/test_parse.py": None},
    ),
    Appeal(
        id="A2",
        task="2",
        test="spec/bug-regression/test_lex.py",
        kind="behaviour",
        reason="It expects the old token names.",
    ),
)

REPAIRING = Appeal(
    id="A3",
    task="2",
    test="spec/bug-regression/test_join.py",
    kind="repair",
    reason="It imports a module the project renamed.",
    state="repairing",
    repairer="6",
    lens="bugs-reviewer",
    start="a1",
)


USAGE = Usage(
    input_tokens=100,
    output_tokens=20,
    cache_creation_input_tokens=30,
    cache_read_input_tokens=40,
    cost_usd=1.25,
    turns=6,
    duration_ms=7000,
)

DELIVERED = ("2", "3")

INTERFACE_CHANGES = ("login takes a token",)

SPENT = Usage(
    input_tokens=300,
    output_tokens=50,
    cache_creation_input_tokens=60,
    cache_read_input_tokens=80,
    cost_usd=2.5,
    credits=0.75,
    turns=9,
    duration_ms=12000,
)

NOTE = (
    "Another record took the number of `docs/00024-a.md`, so orbit renamed it `docs/00025-a.md` "
    "in the tasks still to come. Name it `docs/00025-a.md` from now on."
)

AUTO_NOTE = (
    "The user changed your depth from behaviour to auto: from now on, ask as the Depth "
    "section of your instructions says. Decisions already made stand."
)

ASKED_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)

ZONE = timezone(timedelta(hours=2))

WRITER = TaskSpec(
    prompt="Add the parser", settings=Settings(model="sonnet", tool_access="off"), role="writer"
)

WRITTEN = TaskState(
    id="1",
    task=WRITER,
    status="completed",
    origin="planner",
    attempt=2,
    max_attempts=3,
    usage=USAGE,
)


VERDICT_STATES = (
    FindingState(
        id="f3", title="Check the newline", lens="bugs-reviewer", outcome=VERIFIED_OUTCOME
    ),
    FindingState(id="f4", title="Handle CRLF", lens="bugs-reviewer", outcome=REOPENED_OUTCOME),
)


def landed(proof: ProofState | None, proofs: ProofsKept) -> TaskState:
    findings = (
        FindingState(
            id="f1",
            title="Fix the crash",
            lens="bugs-reviewer",
            blocking=True,
            outcome="filed",
            proof=proof,
            proof_kind=TEST_PROOF,
        ),
        FindingState(
            id="f2",
            title="Rename it",
            lens="bugs-reviewer",
            outcome="dismissed",
            reason="Fine",
            proof_reason=PROOF_REASON,
        ),
        *(VERDICT_STATES if proofs in VERDICTS_KEPT else ()),
    )
    settings = WRITER.settings.model_copy(update={"effort": "low"})
    spec = WRITER.model_copy(update={"settings": settings, "skills": ("python", "application")})
    return WRITTEN.model_copy(
        update={
            "task": spec,
            "usage": USAGE + Usage(credits=0.5),
            "merge": "merged",
            "reviewed": ("2", "3"),
            "findings": findings,
            "commit": "1a2b3c4d",
            "landed_fix": "5",
            "started_at": datetime(2026, 12, 9, 9, 0, tzinfo=UTC),
            "ended_at": datetime(2026, 12, 9, 9, 10, tzinfo=UTC),
            "verify_started_at": datetime(2026, 12, 9, 9, 5, tzinfo=UTC),
            "verify_ended_at": datetime(2026, 12, 9, 9, 8, tzinfo=UTC),
        }
    )


def tasks(proofs: ProofsKept) -> tuple[TaskState, ...]:
    return (
        landed(show_proof(proofs), proofs),
        TaskState(
            id="2",
            task=TaskSpec(prompt="Fix the parser"),
            status="gave_up",
            fixes="1",
            fixes_removed=("6",),
            origin="review",
            attempt=1,
            max_attempts=2,
            batch="b1",
            round=2,
            reason="Gave up",
            reason_detail="The task contradicts itself.",
            scenarios=(3, 5),
        ),
        TaskState(
            id="3",
            task=TaskSpec(prompt="Review the whole codebase", role="reviewer"),
            status="unverified",
            origin="super-review",
            queued_as="review",
            reason="Unit tests failed",
            reason_detail="1 failed, 4 passed",
            proves=ProvedFinding(task="7", finding="F2"),
        ),
        TaskState(
            id="4",
            task=TaskSpec(prompt="Document the parser"),
            status="draft",
            proposed_by="planner",
            edited=True,
        ),
    )


ProofsKept = Literal["scopes", "verdicts", "kinds", "states", "none"]
"""How much of its findings' proving and verdicts a session's format keeps: ``scopes`` adds batch
reviews' recorded scopes to ``verdicts``, which adds batch reviews' verdicts to ``kinds``, its
proof kinds and caps, which add to ``states``."""

VERDICTS_KEPT: frozenset[ProofsKept] = frozenset({"scopes", "verdicts"})

KINDS_KEPT: frozenset[ProofsKept] = VERDICTS_KEPT | {"kinds"}


def show_proof(proofs: ProofsKept) -> ProofState | None:
    return None if proofs == "none" else "proven"


def show_cap(proofs: ProofsKept) -> ProofCap:
    return "over_cap" if proofs in KINDS_KEPT else "within_cap"


def show_scope(proofs: ProofsKept) -> ReviewScope:
    return "verdicts" if proofs == "scopes" else "full"


JUDGED = (
    Finding(
        id="F3",
        role="bugs-reviewer",
        title="parse() skips a blank last line",
        body="",
        severity="normal",
        outcome="verified",
        task="9",
        reason="The fix checks the newline itself.",
        reported_in="3",
    ),
    Finding(
        id="F4",
        role="bugs-reviewer",
        title="parse() drops a CRLF line",
        body="",
        severity="normal",
        outcome="reopened",
        task="9",
        reason="Only the tested input is handled.",
        reported_in="3",
    ),
)


def judging(scope: ReviewScope) -> ReviewGroup:
    return ReviewGroup(
        job=ReviewJob(commits=("c9",), round=1, kind=BatchReview("b2", ("9",), scope=scope)),
        lenses=("10",),
        findings=(
            Finding(
                id="F1",
                role="bugs-reviewer",
                title="Reopened: parse() drops a CRLF line",
                body="Only the tested input is handled.",
                severity="normal",
                reported_in="10",
            ),
        ),
        own=(OwnFinding("10", "b2", "F3"), OwnFinding("10", "b2", "F4")),
    )


def group(kind: FindingKind | None, proofs: ProofsKept) -> ReviewGroup:
    proved = proofs != "none"
    findings = (
        Finding(
            id="F1",
            role="bugs-reviewer",
            title="parse() drops the last line",
            body="It stops at the final newline.",
            severity="blocking",
            outcome="filed",
            task="9",
            reported_in="3",
            kind=kind,
            proof=show_proof(proofs),
            proof_note=PROOF_NOTE if proved else None,
            prover="6" if proved else None,
            proof_kind="test" if proofs in KINDS_KEPT else None,
        ),
        Finding(
            id="F2",
            role="bugs-reviewer",
            title="parse() is slow",
            body="",
            severity="normal",
            outcome="dismissed",
            task="9",
            reason="over the cap",
            reported_in="3",
            proof_cap=show_cap(proofs),
        ),
        *(JUDGED if proofs in VERDICTS_KEPT else ()),
    )
    return ReviewGroup(
        job=ReviewJob(commits=("c3",), round=0, kind=CommitReview(reviewed=("5",))),
        lenses=("3", "7"),
        ended=("3",),
        findings=findings,
        stage="merging",
        merges=("8",),
        provers=("6",) if proved else (),
    )


SUPER_JOB = ReviewJob(commits=("c1", "c2"), round=1, kind=SuperReview())

EVERY_KIND_OF_JOB = {
    "3": SUPER_JOB,
    "4": ReviewJob(commits=("c4",), round=0, kind=KnowledgeReview()),
    "5": ReviewJob(commits=("c5",), round=2, kind=BatchReview("b1", ("1", "2"), ("6",))),
    "6": ReviewJob(commits=("c6",), round=0, kind=SetReview("mutation")),
    "7": ReviewJob(commits=("c7",), round=0, kind=CommitReview(("2",))),
    "8": ReviewJob(commits=("c8",), round=0, kind=OwnReview("lessons")),
}

JOBS_BEFORE_OWN_REVIEWS = {task: job for task, job in EVERY_KIND_OF_JOB.items() if task != "8"}

SUGGESTED = ("fix the parser", "add tests")


def reviews(
    jobs: dict[str, ReviewJob],
    suggested: tuple[str, ...],
    kind: FindingKind | None,
    proofs: ProofsKept,
) -> LaneSnapshot:
    batch = BatchSnapshot(
        round=2,
        cap=4,
        tasks=("2", "5"),
        finished=frozenset({"2"}),
        commits=("c3",),
        missing=("2",),
        landed=("5",),
        filling=False,
    )
    values = {"trigger": "review", "commit": "c2", "landed_since": ""}
    return LaneSnapshot(
        planner=PlannerSnapshot(
            paused=True,
            next_batch=3,
            batches={"b2": batch},
            suggested=suggested,
        ),
        jobs=jobs,
        batches={"3": "b2"},
        templates={"3": ReviewTemplate("Review {commit}.\n\n{landed_since}", values)},
        groups={"b2": group(kind, proofs)}
        | ({"b3": judging(show_scope(proofs))} if proofs in VERDICTS_KEPT else {}),
        severities={"9": "blocking"},
    )


def parked() -> SavedParked:
    return SavedParked(
        task_id="6",
        pair_id="p1",
        state=WRITTEN.model_copy(update={"id": "6"}),
        start="a1",
        tip="a3",
        base="b1",
        subjects=("Add the parser", "Test the parser"),
        ref="refs/orbit/set-aside/a3",
        interface_changes=INTERFACE_CHANGES,
    )


def conversing() -> dict[str, Any]:
    asked = SavedConsultation(number=1, asker="planner", consultant="architect", title="Check X")
    left = asked.model_copy(update={"number": 2, "why": "the session was switched"})
    return {
        "role_settings": {
            "planner": Settings(model="opus", tool_access="full", effort="high"),
            "architect": Settings(model="sonnet", tool_access="restricted", effort="max"),
        },
        "conversations": {
            "planner": SavedConversation(runtime=CLAUDE, handle="conversation-1"),
            "architect": SavedConversation(runtime=CLAUDE, handle="conversation-2"),
        },
        "copies": {
            "architect": SavedCopy(
                path="/repo/.git/orbit/copies/copy-1",
                last_turn=datetime(2026, 10, 17, 14, 25, tzinfo=ZONE),
            )
        },
        "consultations": (asked, left),
        "last_consultation": 2,
        "planner_notes": (NOTE, AUTO_NOTE),
        "planner_depth_notes": DepthNotes("behaviour", AUTO_NOTE),
        "planner_depth": "auto",
    }


def golden(
    jobs: dict[str, ReviewJob] = EVERY_KIND_OF_JOB,
    suggested: tuple[str, ...] = SUGGESTED,
    kind: FindingKind | None = MISSED_USER_KIND,
    proofs: ProofsKept = "scopes",
    appeals: tuple[Appeal, ...] = (*APPEALS, REPAIRING),
) -> SessionRecord:
    experimenter = Usage(cost_usd=1.1, credits=0.5)
    wait = HabitatWait("2", ("protoc", "postgres"), 2, "sha256:slice-1", proven_at=ASKED_AT)
    return SessionRecord(
        version=67,
        id="s-golden",
        name="Golden session",
        created=datetime(2026, 10, 7, 9, 5, tzinfo=UTC),
        last_active=datetime(2026, 10, 17, 14, 30, tzinfo=ZONE),
        **conversing(),
        last_tool_call=3,
        last_task=7,
        autopilot=SavedAutopilot(
            finished=2, in_a_row=1, armed=("3",), carried=("4",), delivered=DELIVERED
        ),
        tasks=tasks(proofs),
        waiting=(
            SavedWaiting(
                state=WRITTEN,
                count=2,
                subjects=("Add the parser", "Test the parser"),
                interface_changes=INTERFACE_CHANGES,
            ),
        ),
        parked=(parked(),),
        habitat_wait=wait,
        appeals=appeals,
        last_appeal=len(appeals),
        unchecked=UNCHECKED,
        reviews=reviews(jobs, suggested, kind, proofs),
        spent=SPENT,
        role_spent={"planner": Usage(cost_usd=0.4), "experimenter": experimenter},
        caused_spent={"planner": {"experimenter": experimenter}},
    )


def unproving(tasks: tuple[TaskState, ...]) -> tuple[TaskState, ...]:
    return tuple(
        each.model_copy(
            update={
                "findings": tuple(
                    finding.model_copy(update={"proof_kind": None, "proof_reason": None})
                    for finding in each.findings
                )
            }
        )
        for each in tasks
    )


def unproved(record: SessionRecord) -> SessionRecord:
    return record.model_copy(update={"tasks": unproving(record.tasks)})


def unlinking(tasks: tuple[TaskState, ...]) -> tuple[TaskState, ...]:
    return unproving(
        tuple(each.model_copy(update={"scenarios": (), "proves": None}) for each in tasks)
    )


def unskipping(tasks: tuple[TaskState, ...]) -> tuple[TaskState, ...]:
    return unlinking(tuple(each.model_copy(update={"fixes_removed": ()}) for each in tasks))


def unlinked(record: SessionRecord) -> SessionRecord:
    return record.model_copy(update={"tasks": unlinking(record.tasks)})


def unfixed(tasks: tuple[TaskState, ...]) -> tuple[TaskState, ...]:
    return unskipping(tuple(each.model_copy(update={"landed_fix": None}) for each in tasks))


def unremoved(record: SessionRecord) -> SessionRecord:
    return record.model_copy(update={"tasks": unskipping(record.tasks)})


def unstarted(record: SessionRecord) -> SessionRecord:
    appeals = tuple(replace(each, start=None) for each in record.appeals)
    return unremoved(record.model_copy(update={"appeals": appeals}))


def unkept(record: SessionRecord) -> SessionRecord:
    return unstarted(record.model_copy(update={"unchecked": ()}))


def unlanded(record: SessionRecord) -> SessionRecord:
    return unkept(record.model_copy(update={"tasks": unfixed(record.tasks)}))


def unchanged(record: SessionRecord) -> SessionRecord:
    waiting = tuple(each.model_copy(update={"interface_changes": ()}) for each in record.waiting)
    parked = tuple(each.model_copy(update={"interface_changes": ()}) for each in record.parked)
    return unlanded(record.model_copy(update={"waiting": waiting, "parked": parked}))


def undelivered(record: SessionRecord) -> SessionRecord:
    autopilot = record.autopilot
    assert autopilot is not None
    kept = autopilot.model_copy(update={"delivered": ()})
    return unchanged(record.model_copy(update={"autopilot": kept}))


def golden_rows(fixture: Path = SESSION_V67) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    saved = json.loads(fixture.read_text(encoding="utf-8"))
    return saved["record"], saved["tasks"]


def read_golden(record: dict[str, Any]) -> SessionRecord | Unreadable:
    _, rows = golden_rows()
    return parse_record(json.dumps(record), [json.dumps(row) for row in rows])


CONCERNS = (Concern("2", "retries aren't bounded"), Concern("5", "the flag is undocumented"))


def concerned(record: SessionRecord) -> SessionRecord:
    """``record`` with concerns on its commit and batch review jobs and its open batch."""
    lane = record.reviews
    assert lane is not None
    jobs = {
        task: replace(job, kind=replace(job.kind, concerns=CONCERNS))
        if isinstance(job.kind, CommitReview | BatchReview)
        else job
        for task, job in lane.jobs.items()
    }
    batches = {
        name: batch.model_copy(update={"concerns": CONCERNS})
        for name, batch in lane.planner.batches.items()
    }
    planner = lane.planner.model_copy(update={"batches": batches})
    reviews = lane.model_copy(update={"jobs": jobs, "planner": planner})
    return record.model_copy(update={"reviews": reviews})


HELD_CONCERN = "retries aren't bounded"
PARKED_CONCERN = "the flag is undocumented"


def held_concerned(record: SessionRecord) -> SessionRecord:
    """``record`` with a concern on its waiting and its parked work."""
    waiting = tuple(
        each.model_copy(update={"concerns": (HELD_CONCERN,)}) for each in record.waiting
    )
    parked = tuple(
        each.model_copy(update={"concerns": (PARKED_CONCERN,)}) for each in record.parked
    )
    return record.model_copy(update={"waiting": waiting, "parked": parked})


def booked(record: SessionRecord, booked_at: str | None = None) -> SessionRecord:
    """``record`` with the review of its waiting work booked as it was committed waiting, at
    ``booked_at``."""
    changed = {"reviewed": "booked", "booked_at": booked_at}
    waiting = tuple(each.model_copy(update=changed) for each in record.waiting)
    return record.model_copy(update={"waiting": waiting})


def test_a_version_67_session_file_reads_as_its_record() -> None:
    record, rows = golden_rows()
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == booked(held_concerned(concerned(golden())), BOOKED_AT)


def test_a_session_record_is_written_in_the_version_67_format_its_tasks_in_rows() -> None:
    record = booked(held_concerned(concerned(golden())), BOOKED_AT)
    written = json.loads(record_json(record)), [json.loads(task_json(t)) for t in record.tasks]
    assert written == golden_rows(), BUMP.format(fixture=SESSION_V67.name)


def test_a_version_66_session_file_reads_as_its_record_its_booking_commit_unknown() -> None:
    record, rows = golden_rows(SESSION_V66)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == booked(held_concerned(concerned(golden())))
    assert isinstance(read, SessionRecord)
    assert [each.booked_at for each in read.waiting] == [None]


def test_a_version_65_session_file_reads_as_its_record_its_held_work_reviewed_as_it_lands() -> None:
    record, rows = golden_rows(SESSION_V65)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == held_concerned(concerned(golden()))
    assert isinstance(read, SessionRecord)
    assert [each.reviewed for each in read.waiting] == ["at_landing"]


def test_a_version_64_session_file_reads_as_its_record_its_held_work_with_no_concerns() -> None:
    record, rows = golden_rows(SESSION_V64)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == concerned(golden())
    assert isinstance(read, SessionRecord)
    assert [each.concerns for each in read.waiting] == [()]
    assert [each.concerns for each in read.parked] == [()]


def test_a_version_63_session_file_reads_as_its_record_with_no_concerns() -> None:
    record, rows = golden_rows(SESSION_V63)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == golden()
    assert isinstance(read, SessionRecord) and read.reviews is not None
    assert [job.concerns for job in read.reviews.jobs.values()] == [()] * len(EVERY_KIND_OF_JOB)
    assert [batch.concerns for batch in read.reviews.planner.batches.values()] == [()]


def test_a_version_62_session_file_reads_as_its_record_its_goal_held_until_it_runs() -> None:
    record, rows = golden_rows(SESSION_V62)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == golden()
    assert isinstance(read, SessionRecord) and read.autopilot is not None
    assert read.autopilot.hold == "until_run"


def test_a_version_61_session_file_reads_as_its_record_its_findings_without_proof_words() -> None:
    record, rows = golden_rows(SESSION_V61)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == unproved(golden())


def test_a_version_60_session_file_reads_as_its_record_its_tasks_linked_to_nothing() -> None:
    record, rows = golden_rows(SESSION_V60)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == unlinked(golden())


def test_a_version_59_session_file_reads_as_its_record_its_fixes_skipping_no_removed_task() -> None:
    record, rows = golden_rows(SESSION_V59)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == unremoved(golden())


def test_a_version_58_session_file_reads_as_its_record_its_appeals_read_at_the_base() -> None:
    record, rows = golden_rows(SESSION_V58)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == unstarted(golden())


def test_a_version_57_session_file_reads_as_its_record_with_no_work_kept_unchecked() -> None:
    record, rows = golden_rows(SESSION_V57)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == unkept(golden())


def test_a_version_56_session_file_reads_as_its_record_its_tasks_completed_by_no_fix() -> None:
    record, rows = golden_rows(SESSION_V56)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == unlanded(golden())


def need_and_landed_fix(version: int) -> SessionRecord | Unreadable:
    record, rows = golden_rows(SESSION_V56)
    need = rows[2] | {"id": "7", "status": "completed", "reason": "", "reason_detail": ""}
    fix = need | {"id": "8", "fixes": "7", "commit": "abc"}
    texts = [json.dumps(row) for row in (*rows, need, fix)]
    return parse_record(json.dumps(record | {"version": version}), texts)


def test_a_version_56_session_keeps_a_need_completed_through_its_landed_fix_landed() -> None:
    read = need_and_landed_fix(56)
    assert isinstance(read, SessionRecord)
    assert [each.landed_fix for each in read.tasks[-2:]] == ["8", None]
    assert {"7", "8"} <= list_landed_tasks(read.tasks)


def test_a_version_57_session_is_read_with_the_landed_fixes_it_recorded_alone() -> None:
    read = need_and_landed_fix(57)
    assert isinstance(read, SessionRecord)
    assert [each.landed_fix for each in read.tasks[-2:]] == [None, None]


def test_a_version_55_session_file_reads_as_its_record_its_work_with_no_interface_lines() -> None:
    record, rows = golden_rows(SESSION_V55)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == unchanged(golden())


def test_a_version_54_session_file_reads_as_its_record_its_goal_having_delivered_nothing() -> None:
    record, rows = golden_rows(SESSION_V54)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == undelivered(golden())


def test_a_version_53_session_file_reads_as_its_record_its_batch_reviews_full() -> None:
    record, rows = golden_rows(SESSION_V53)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == undelivered(golden(proofs="verdicts"))


def test_a_version_52_session_file_reads_as_its_record_without_verdicts() -> None:
    record, rows = golden_rows(SESSION_V52)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == undelivered(golden(proofs="kinds"))


def test_a_version_51_session_file_reads_as_its_record_its_findings_without_kinds_or_cap() -> None:
    record, rows = golden_rows(SESSION_V51)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == undelivered(golden(proofs="states"))


def test_a_version_50_session_file_reads_as_its_record_its_appeals_without_repairs() -> None:
    record, rows = golden_rows(SESSION_V50)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == undelivered(golden(appeals=APPEALS, proofs="states"))


def test_a_version_49_session_file_reads_as_its_record_without_appeals() -> None:
    record, rows = golden_rows(SESSION_V49)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == undelivered(golden(appeals=(), proofs="states"))


def test_a_version_61_session_files_task_rows_read_as_its_tasks_alone() -> None:
    _, rows = golden_rows()
    assert parse_tasks([json.dumps(row) for row in rows]) == golden().tasks


def test_a_version_46_session_files_task_rows_read_as_its_tasks_their_findings_of_no_kind() -> None:
    _, rows = golden_rows(SESSION_V46)
    read = parse_tasks([json.dumps(row) for row in rows])
    assert read == unfixed(
        golden(JOBS_BEFORE_OWN_REVIEWS, kind=None, proofs="none", appeals=()).tasks
    )


def test_a_task_row_that_isnt_json_leaves_the_tasks_unreadable() -> None:
    read = parse_tasks(["{oops"])
    assert isinstance(read, Unreadable) and read.reason.startswith("a task's row isn't JSON")


def test_a_task_row_that_isnt_a_task_leaves_the_tasks_unreadable() -> None:
    assert parse_tasks(['{"id": "1"}']) == Unreadable("task: Field required")


def test_a_version_48_session_file_reads_as_its_record_without_proofs_or_provers() -> None:
    record, rows = golden_rows(SESSION_V48)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == undelivered(golden(proofs="none", appeals=()))


def test_a_version_47_session_file_reads_as_its_record_without_reviews_of_their_own() -> None:
    record, rows = golden_rows(SESSION_V47)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == undelivered(golden(JOBS_BEFORE_OWN_REVIEWS, proofs="none", appeals=()))


def test_a_version_46_session_file_reads_as_its_record_its_findings_of_no_kind() -> None:
    record, rows = golden_rows(SESSION_V46)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == undelivered(
        golden(JOBS_BEFORE_OWN_REVIEWS, kind=None, proofs="none", appeals=())
    )


def test_a_version_45_session_file_reads_as_its_record_its_suggested_titles_in_saved_order() -> (
    None
):
    record, rows = golden_rows(SESSION_V45)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == undelivered(
        golden(JOBS_BEFORE_OWN_REVIEWS, ("fix the parser",), None, "none", ())
    )


def read_suggested(fixture: Path, titles: list[str]) -> tuple[str, ...]:
    record, rows = golden_rows(fixture)
    planner = record["reviews"]["planner"] | {"suggested": titles}
    reviews = record["reviews"] | {"planner": planner}
    read = parse_record(json.dumps(record | {"reviews": reviews}), [json.dumps(r) for r in rows])
    assert isinstance(read, SessionRecord) and read.reviews is not None
    restored = ReviewPlanner(ReviewLimits())
    restored.restore(read.reviews.planner)
    return restored.snapshot().suggested


def test_a_version_45_sessions_suggested_titles_restore_in_saved_order_not_sorted() -> None:
    titles = ["tidy the lexer", "add tests", "fix the parser", "bump the docs"]
    assert read_suggested(SESSION_V45, titles) == tuple(titles)


def test_a_version_45_session_with_too_many_suggested_titles_keeps_the_last_by_position() -> None:
    titles = [f"title {number}" for number in reversed(range(MAX_ACCEPTED_TITLES + 100))]
    assert read_suggested(SESSION_V45, titles) == tuple(titles[-MAX_ACCEPTED_TITLES:])


def test_a_version_44_session_file_reads_as_its_record_its_whole_review_a_super_review() -> None:
    record, rows = golden_rows(SESSION_V44)
    read = parse_record(json.dumps(record), [json.dumps(row) for row in rows])
    assert read == undelivered(golden({"3": SUPER_JOB}, ("fix the parser",), None, "none", ()))


def old_job(**fields: Any) -> dict[str, Any]:
    return {"commits": ["c1"], "round": 1, "batch": None, "missing": [], "whole": False} | fields


def read_old_jobs(jobs: dict[str, Any]) -> LaneSnapshot | None:
    record, rows = golden_rows(SESSION_V44)
    lane = record["reviews"] | {"jobs": jobs, "groups": {"b2": {"job": jobs["5"]}}}
    read = parse_record(json.dumps(record | {"reviews": lane}), [json.dumps(r) for r in rows])
    assert isinstance(read, SessionRecord)
    return read.reviews


def test_a_version_44_sessions_review_jobs_restore_to_the_kinds_their_fields_meant() -> None:
    lane = read_old_jobs(
        {
            "3": old_job(whole=True),
            "4": old_job(whole=True, batch="b1", missing=["6"], reviewed=["1"]),
            "5": old_job(batch="b1", missing=["6"], reviewed=["1", "2"]),
            "6": old_job(check_set="mutation"),
            "7": old_job(reviewed=["2"]),
            "8": {"commits": ["c1"], "round": 1, "batch": None},
        }
    )
    assert lane is not None
    assert {task: job.kind for task, job in lane.jobs.items()} == {
        "3": SuperReview(),
        "4": SuperReview(),
        "5": BatchReview("b1", ("1", "2"), ("6",)),
        "6": SetReview("mutation"),
        "7": CommitReview(("2",)),
        "8": CommitReview(),
    }
    assert lane.groups["b2"].job == lane.jobs["5"]


@pytest.mark.parametrize(
    ("reviews", "key"),
    [
        ("none", "reviews"),
        ({"planner": {}, "jobs": ["x"]}, "reviews.jobs"),
        ({"planner": {}, "jobs": {"3": "x"}}, "reviews.jobs.3"),
        ({"planner": {}, "groups": {"b2": "x"}}, "reviews.groups.b2"),
        ({"planner": {}, "groups": {"b2": {"lenses": []}}}, "reviews.groups.b2.job"),
    ],
)
def test_a_version_44_record_whose_reviews_are_malformed_is_unreadable_naming_the_key(
    reviews: object, key: str
) -> None:
    record, _ = golden_rows(SESSION_V44)
    read = parse_record(json.dumps(record | {"reviews": reviews}))
    assert isinstance(read, Unreadable) and read.reason.startswith(f"{key}:")


def with_job_kind(record: dict[str, Any], where: str, kind: dict[str, Any] | None) -> object:
    reviews = record["reviews"]
    job = {"commits": ["c1"], "round": 0} | ({} if kind is None else {"kind": kind})
    if where == "jobs":
        return reviews | {"jobs": reviews["jobs"] | {"3": job}}
    return reviews | {"groups": {"b2": reviews["groups"]["b2"] | {"job": job}}}


@pytest.mark.parametrize(
    "kind", [{"type": "bogus"}, {}, None], ids=["unknown", "untagged", "missing"]
)
@pytest.mark.parametrize(
    ("where", "key"), [("jobs", "reviews.jobs.3.kind"), ("groups", "reviews.groups.b2.job.kind")]
)
def test_a_record_whose_job_kind_is_unknown_or_missing_is_unreadable_naming_its_path(
    kind: dict[str, Any] | None, where: str, key: str
) -> None:
    record, _ = golden_rows()
    read = read_golden(record | {"reviews": with_job_kind(record, where, kind)})
    assert isinstance(read, Unreadable) and read.reason.startswith(f"{key}:")


HOLDING_TASKS = {
    "version": 33,
    "id": "s-old",
    "name": "Old session",
    "created": "2026-10-07T09:05:00Z",
    "last_active": "2026-10-17T14:30:00+02:00",
    "tasks": [{"id": "1", "task": {"prompt": "Add the parser"}, "status": "completed"}],
    "planner_depth": "product",
}
"""A record as an orbit at version 33 wrote it, the last to hold its tasks itself."""

BEFORE_PARKING = {
    "version": 43,
    "id": "s-old",
    "name": "Old session",
    "created": "2026-10-07T09:05:00Z",
    "last_active": "2026-10-17T14:30:00+02:00",
    "habitat_wait": {"task_id": "1", "needs": ["protoc"], "asks": 1},
}
"""A record as an orbit at version 43 wrote it, the last this one refuses, its tasks in rows."""


@pytest.mark.parametrize("old", [HOLDING_TASKS, BEFORE_PARKING])
def test_a_session_record_of_an_older_format_is_refused_with_how_to_upgrade_it(
    old: dict[str, Any],
) -> None:
    row = json.dumps({"id": "1", "task": {"prompt": "Add the parser"}, "status": "completed"})
    assert parse_record(json.dumps(old), [row]) == Unreadable(
        f"it was written by an older orbit (format {old['version']}; this one reads from 44): "
        "an orbit from before 2026-12-21 upgrades it by opening it"
    )


def test_a_session_restores_its_planners_notes_and_depth_heard_as_saved() -> None:
    read = read_golden(golden_rows()[0])
    assert isinstance(read, SessionRecord)
    assert load_planner_notes(read) == PlannerNotes(
        (NOTE, AUTO_NOTE), DepthNotes("behaviour", AUTO_NOTE)
    )


def test_a_record_whose_pending_depth_note_isnt_among_its_notes_is_unreadable() -> None:
    record, _ = golden_rows()
    read = read_golden(record | {"planner_notes": [NOTE]})
    assert isinstance(read, Unreadable)
    assert read.reason.endswith("the planner's pending depth note isn't among its notes")
    assert read.reason.startswith("planner_depth_notes:")


def test_a_record_with_a_pending_depth_note_but_no_depth_heard_is_unreadable() -> None:
    record, _ = golden_rows()
    notes = {"heard": None, "pending": AUTO_NOTE}
    read = read_golden(record | {"planner_depth_notes": notes})
    assert isinstance(read, Unreadable)
    assert read.reason.startswith("planner_depth_notes:")
    assert read.reason.endswith("a pending depth note needs the depth heard")


def test_a_session_restores_its_tasks_wait_for_the_habitat_as_saved() -> None:
    read = read_golden(golden_rows()[0])
    assert isinstance(read, SessionRecord)
    wait = HabitatWait("2", ("protoc", "postgres"), 2, "sha256:slice-1", proven_at=ASKED_AT)
    assert read.habitat_wait == wait


def test_a_wait_for_the_habitat_is_written_and_read_back_as_it_was() -> None:
    wait = HabitatWait("3", ("ffmpeg",), 2, None, "rerunning", ASKED_AT)
    record = golden().model_copy(update={"habitat_wait": wait, "tasks": ()})
    assert parse_record(record_json(record)) == record


@pytest.mark.parametrize(
    ("change", "key"),
    [
        ({"task_id": ""}, "habitat_wait.task_id"),
        ({"needs": []}, "habitat_wait.needs"),
        ({"asks": 0}, "habitat_wait.asks"),
        ({"state": "done"}, "habitat_wait.state"),
        ({"proven_at": "2026-12-13T09:00:00"}, "habitat_wait.proven_at"),
        ({"since": 1}, "habitat_wait.since"),
    ],
)
def test_a_record_whose_wait_for_the_habitat_is_invalid_is_unreadable_naming_the_key(
    change: dict[str, Any], key: str
) -> None:
    record, _ = golden_rows()
    read = read_golden(record | {"habitat_wait": record["habitat_wait"] | change})
    assert isinstance(read, Unreadable)
    assert read.reason.startswith(f"{key}:")


def test_a_record_with_an_unknown_key_in_what_its_planner_heard_is_unreadable() -> None:
    record, _ = golden_rows()
    notes = record["planner_depth_notes"] | {"said": "x"}
    read = read_golden(record | {"planner_depth_notes": notes})
    assert isinstance(read, Unreadable)
    assert read.reason.startswith("planner_depth_notes.said:")


def test_a_record_holds_the_tasks_of_its_rows_not_its_own() -> None:
    record, rows = golden_rows()
    read = parse_record(json.dumps(record | {"tasks": rows}), [json.dumps(rows[1])])
    assert isinstance(read, SessionRecord) and [t.id for t in read.tasks] == ["2"]


@pytest.mark.parametrize("status", ["draft", "pending", "completed"])
def test_a_task_the_startup_fix_trigger_once_added_still_reads_as_it_was_saved(status: str) -> None:
    record, rows = golden_rows()
    fix = rows[0] | {"id": "9", "origin": "startup-fix", "status": status}
    read = parse_record(json.dumps(record), [json.dumps(fix)])
    assert isinstance(read, SessionRecord)
    (state,) = read.tasks
    assert (state.id, state.origin, state.status, state.task.role) == (
        "9",
        "startup-fix",
        status,
        rows[0]["task"]["role"],
    )


def test_a_record_with_a_task_row_that_isnt_json_is_unreadable() -> None:
    record, _ = golden_rows()
    read = parse_record(json.dumps(record), ["{not json"])
    assert isinstance(read, Unreadable) and read.reason.startswith("a task's row isn't JSON:")


def test_a_review_of_a_sets_report_reads_back_as_it_was_written() -> None:
    record = golden()
    lane = record.reviews
    assert lane is not None
    job = ReviewJob(commits=("c9",), round=0, kind=SetReview("mutation"))
    reported = record.model_copy(update={"reviews": lane.model_copy(update={"jobs": {"8": job}})})
    assert reread(reported) == reported


def test_a_record_with_work_waiting_of_no_commits_is_unreadable() -> None:
    record, _ = golden_rows()
    record["waiting"][0]["count"] = 0
    read = parse_record(json.dumps(record))
    assert isinstance(read, Unreadable) and read.reason.startswith("waiting.0.count:")
