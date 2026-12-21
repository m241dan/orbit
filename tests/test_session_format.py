"""The saved formats, pinned by golden files: a session record of the oldest format read and a
review count as an older orbit wrote them still read the same, and this orbit still writes them
so."""

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.domain.depth_notes import DepthNotes, PlannerNotes
from orbit.agent.domain.habitat_waits import HabitatWait
from orbit.agent.domain.repository_state import parse_review_count
from orbit.agent.domain.reviews import (
    BatchSnapshot,
    Finding,
    LaneSnapshot,
    PlannerSnapshot,
    ReviewGroup,
    ReviewJob,
    ReviewTemplate,
    SuperReviewCount,
)
from orbit.agent.domain.runtimes import CLAUDE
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
    record_json,
    task_json,
)
from orbit.protocol import (
    FindingState,
    Settings,
    TaskSpec,
    TaskState,
    Usage,
)
from tests.session_builders import review_count_json
from tests.task_rows_helpers import reread

FIXTURES = Path(__file__).parent / "fixtures"

BUMP = (
    "The saved session format changed. Don't edit {fixture}: bump FORMAT_VERSION, change the "
    "older records still read where parse_record upgrades them if they need changing, and pin "
    "the new format with a fixture of its own and a test that the old fixture reads as it."
)

# Never edit this for a format change: it's what an orbit at version 44 wrote, the oldest this
# one reads, and it still needs to read. A new version gets its own fixture (session-v45.json)
# and a test that this one reads as it. A fixture holds the ``record`` and its ``tasks``' rows
# apart, as they're saved.
SESSION_V44 = FIXTURES / "session-v44.json"

COUNT_CHANGED = (
    "The saved review count format changed. Don't edit REVIEW_COUNT_V1: the counts orbits "
    "have saved would read as 0, so keep reading them and pin the new format separately."
)

# Never edit this for a format change: it's what orbits have saved as a repository's review
# count, and they still need to read.
REVIEW_COUNT_V1 = '{"since_super":7}'

USAGE = Usage(
    input_tokens=100,
    output_tokens=20,
    cache_creation_input_tokens=30,
    cache_read_input_tokens=40,
    cost_usd=1.25,
    turns=6,
    duration_ms=7000,
)

# What the session spent, its planner and a task since removed included.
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
"""The note of a change of the planner's depth as the fixture saves it pending."""

ASKED_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
"""When the habitat was last proven as the fixture's task last asked for it."""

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
"""The fixture's first task as its work waiting and parked keeps it."""


def landed() -> TaskState:
    """The fixture's first task: completed at a low effort with its skills, its work merged
    as a commit, reviewing two others with a filed blocking finding and a dismissed one, and
    timed."""
    findings = (
        FindingState(
            id="f1", title="Fix the crash", lens="bugs-reviewer", blocking=True, outcome="filed"
        ),
        FindingState(
            id="f2", title="Rename it", lens="bugs-reviewer", outcome="dismissed", reason="Fine"
        ),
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
            "started_at": datetime(2026, 12, 9, 9, 0, tzinfo=UTC),
            "ended_at": datetime(2026, 12, 9, 9, 10, tzinfo=UTC),
            "verify_started_at": datetime(2026, 12, 9, 9, 5, tzinfo=UTC),
            "verify_ended_at": datetime(2026, 12, 9, 9, 8, tzinfo=UTC),
        }
    )


def tasks() -> tuple[TaskState, ...]:
    """The fixture's tasks: one landed, one that gave up, a review booked in the review lane
    and a draft the planner proposed and edited."""
    return (
        landed(),
        TaskState(
            id="2",
            task=TaskSpec(prompt="Fix the parser"),
            status="gave_up",
            fixes="1",
            origin="review",
            attempt=1,
            max_attempts=2,
            batch="b1",
            round=2,
            reason="Gave up",
            reason_detail="The task contradicts itself.",
        ),
        TaskState(
            id="3",
            task=TaskSpec(prompt="Review the whole codebase", role="reviewer"),
            status="unverified",
            origin="super-review",
            queued_as="review",
            reason="Unit tests failed",
            reason_detail="1 failed, 4 passed",
        ),
        TaskState(
            id="4",
            task=TaskSpec(prompt="Document the parser"),
            status="draft",
            proposed_by="planner",
            edited=True,
        ),
    )


def group() -> ReviewGroup:
    """The fixture's review under way of two lenses, one ended having reported two findings in
    its task 3, its merge pass, task 8, having filed the first as task 9."""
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
        ),
    )
    return ReviewGroup(
        job=ReviewJob(commits=("c3",), round=0, batch=None, reviewed=("5",)),
        lenses=("3", "7"),
        ended=("3",),
        findings=findings,
        stage="merging",
        merges=("8",),
    )


def reviews() -> LaneSnapshot:
    """The fixture's review lane: a batch open, a review booked with what it's rendered from,
    and a review under way."""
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
    job = ReviewJob(
        commits=("c1", "c2"), round=1, batch="b1", missing=("6",), whole=True, reviewed=("1", "2")
    )
    values = {"trigger": "review", "commit": "c2", "landed_since": ""}
    return LaneSnapshot(
        planner=PlannerSnapshot(
            paused=True,
            next_batch=3,
            batches={"b2": batch},
            suggested=frozenset({"fix the parser"}),
        ),
        jobs={"3": job},
        batches={"3": "b2"},
        templates={"3": ReviewTemplate("Review {commit}.\n\n{landed_since}", values)},
        groups={"b2": group()},
        severities={"9": "blocking"},
    )


def parked() -> SavedParked:
    """The fixture's work parked: task 6's, for the pair p1, its two commits kept on their
    set-aside ref."""
    return SavedParked(
        task_id="6",
        pair_id="p1",
        state=WRITTEN.model_copy(update={"id": "6"}),
        start="a1",
        tip="a3",
        base="b1",
        subjects=("Add the parser", "Test the parser"),
        ref="refs/orbit/set-aside/a3",
    )


def conversing() -> dict[str, Any]:
    """The fixture's conversational roles: the planner's and the architect's settings and
    conversations, the copy the architect works in, their consultations, one pending and one
    left, and what the planner is still to hear, a change to the auto depth pending."""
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


def golden() -> SessionRecord:
    """The record the version 44 fixture holds."""
    experimenter = Usage(cost_usd=1.1, credits=0.5)
    wait = HabitatWait("2", ("protoc", "postgres"), 2, "sha256:slice-1", proven_at=ASKED_AT)
    return SessionRecord(
        version=44,
        id="s-golden",
        name="Golden session",
        created=datetime(2026, 10, 7, 9, 5, tzinfo=UTC),
        last_active=datetime(2026, 10, 17, 14, 30, tzinfo=ZONE),
        **conversing(),
        last_tool_call=3,
        last_task=7,
        autopilot=SavedAutopilot(finished=2, in_a_row=1, armed=("3",), carried=("4",)),
        tasks=tasks(),
        waiting=(
            SavedWaiting(state=WRITTEN, count=2, subjects=("Add the parser", "Test the parser")),
        ),
        parked=(parked(),),
        habitat_wait=wait,
        reviews=reviews(),
        spent=SPENT,
        role_spent={"planner": Usage(cost_usd=0.4), "experimenter": experimenter},
        caused_spent={"planner": {"experimenter": experimenter}},
    )


def golden_rows() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The version 44 fixture: the record, and its tasks' rows."""
    fixture = json.loads(SESSION_V44.read_text(encoding="utf-8"))
    return fixture["record"], fixture["tasks"]


def read_golden(record: dict[str, Any]) -> SessionRecord | Unreadable:
    """``record`` in place of the one the fixture holds, read with the fixture's tasks' rows."""
    _, rows = golden_rows()
    return parse_record(json.dumps(record), [json.dumps(row) for row in rows])


def test_a_version_44_session_file_reads_as_its_record() -> None:
    assert read_golden(golden_rows()[0]) == golden()


def test_a_session_record_is_written_in_the_version_44_format_its_tasks_in_rows() -> None:
    record = golden()
    written = json.loads(record_json(record)), [json.loads(task_json(t)) for t in record.tasks]
    assert written == golden_rows(), BUMP.format(fixture=SESSION_V44.name)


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
"""A record as an orbit at version 43 wrote it, the last before this one's, its tasks in rows."""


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
    job = ReviewJob(commits=("c9",), round=0, batch=None, check_set="mutation")
    reported = record.model_copy(update={"reviews": lane.model_copy(update={"jobs": {"8": job}})})
    assert reread(reported) == reported


def test_a_record_with_work_waiting_of_no_commits_is_unreadable() -> None:
    record, _ = golden_rows()
    record["waiting"][0]["count"] = 0
    read = parse_record(json.dumps(record))
    assert isinstance(read, Unreadable) and read.reason.startswith("waiting.0.count:")


def test_a_version_1_review_count_reads_as_its_count_with_no_last_super_commit() -> None:
    assert parse_review_count(REVIEW_COUNT_V1) == SuperReviewCount(7)


def test_a_review_count_is_written_in_the_version_1_format() -> None:
    written = json.loads(review_count_json(7))
    assert written == json.loads(REVIEW_COUNT_V1), COUNT_CHANGED
