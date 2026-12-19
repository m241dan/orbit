"""The saved formats, pinned by golden files: a session record and a review count as an
older orbit wrote them still read the same, and this orbit still writes them so."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.domain.depth_notes import DepthNotes, PlannerNotes
from orbit.agent.domain.endings import QUEUED_BEFORE_LENSES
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
from orbit.agent.domain.roles import word_depth_note
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.sessions import (
    SavedAutopilot,
    SavedConsultation,
    SavedConversation,
    SavedCopy,
    SavedDepthNotes,
    SavedHabitatWait,
    SavedParked,
    SavedWaiting,
    SessionRecord,
    Unreadable,
    load_habitat_wait,
    load_planner_notes,
    parse_record,
    record_json,
    save_habitat_wait,
    task_json,
)
from orbit.protocol import (
    INVALID,
    EditRefusal,
    Effort,
    FindingState,
    Settings,
    TaskSpec,
    TaskState,
    ToolAccess,
    Usage,
    WorkspaceLevel,
    edit_refusal,
)
from tests.session_builders import review_count_json
from tests.task_rows_helpers import reread

FIXTURES = Path(__file__).parent / "fixtures"

BUMP = (
    "The saved session format changed. Don't edit {fixture}: bump FORMAT_VERSION, add a "
    "_MIGRATIONS entry from the old version, and pin the new one with a fixture of its own "
    "and a test that the old fixture migrates to it."
)

# Never edit these for a format change: they're what orbits at versions 1 to 44 wrote, and
# they still need to read. A new version gets its own fixture (session-v45.json) and a
# migration test from the last one. From version 34 on, a fixture holds the ``record`` and its
# ``tasks``' rows apart, as they're saved.
SESSION_V1 = FIXTURES / "session-v1.json"
SESSION_V2 = FIXTURES / "session-v2.json"
SESSION_V3 = FIXTURES / "session-v3.json"
SESSION_V4 = FIXTURES / "session-v4.json"
SESSION_V5 = FIXTURES / "session-v5.json"
SESSION_V6 = FIXTURES / "session-v6.json"
SESSION_V7 = FIXTURES / "session-v7.json"
SESSION_V8 = FIXTURES / "session-v8.json"
SESSION_V9 = FIXTURES / "session-v9.json"
SESSION_V10 = FIXTURES / "session-v10.json"
SESSION_V11 = FIXTURES / "session-v11.json"
SESSION_V12 = FIXTURES / "session-v12.json"
SESSION_V13 = FIXTURES / "session-v13.json"
SESSION_V14 = FIXTURES / "session-v14.json"
SESSION_V15 = FIXTURES / "session-v15.json"
SESSION_V16 = FIXTURES / "session-v16.json"
SESSION_V17 = FIXTURES / "session-v17.json"
SESSION_V18 = FIXTURES / "session-v18.json"
SESSION_V19 = FIXTURES / "session-v19.json"
SESSION_V20 = FIXTURES / "session-v20.json"
SESSION_V21 = FIXTURES / "session-v21.json"
SESSION_V22 = FIXTURES / "session-v22.json"
SESSION_V23 = FIXTURES / "session-v23.json"
SESSION_V24 = FIXTURES / "session-v24.json"
SESSION_V25 = FIXTURES / "session-v25.json"
SESSION_V26 = FIXTURES / "session-v26.json"
SESSION_V27 = FIXTURES / "session-v27.json"
SESSION_V28 = FIXTURES / "session-v28.json"
SESSION_V29 = FIXTURES / "session-v29.json"
SESSION_V30 = FIXTURES / "session-v30.json"
SESSION_V31 = FIXTURES / "session-v31.json"
SESSION_V32 = FIXTURES / "session-v32.json"
SESSION_V33 = FIXTURES / "session-v33.json"
SESSION_V34 = FIXTURES / "session-v34.json"
SESSION_V35 = FIXTURES / "session-v35.json"
SESSION_V36 = FIXTURES / "session-v36.json"
SESSION_V37 = FIXTURES / "session-v37.json"
SESSION_V38 = FIXTURES / "session-v38.json"
SESSION_V39 = FIXTURES / "session-v39.json"
SESSION_V40 = FIXTURES / "session-v40.json"
SESSION_V41 = FIXTURES / "session-v41.json"
SESSION_V42 = FIXTURES / "session-v42.json"
SESSION_V43 = FIXTURES / "session-v43.json"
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
    turns=9,
    duration_ms=12000,
)


def tasks() -> tuple[TaskState, ...]:
    spec = TaskSpec(
        prompt="Add the parser", settings=Settings(model="sonnet", tool_access="off"), role="writer"
    )
    usage = USAGE
    return (
        TaskState(
            id="1",
            task=spec,
            status="completed",
            origin="planner",
            attempt=2,
            max_attempts=3,
            usage=usage,
        ),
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
        ),
        TaskState(
            id="3",
            task=TaskSpec(prompt="Review the whole codebase", role="reviewer"),
            status="unverified",
            origin="super-review",
            queued_as="review",  # Booked in the review lane, as each version's jobs say.
        ),
        TaskState(id="4", task=TaskSpec(prompt="Document the parser"), status="draft"),
    )


def reviews(
    landed: tuple[str, ...] = (),
    reviewed: tuple[str, ...] = (),
    suggested: frozenset[str] = frozenset(),
) -> LaneSnapshot:
    """The review lane's state, its batch's ``landed`` tasks and its job's ``reviewed`` ones
    as version 5 keeps them, and the titles its planner ``suggested`` as version 6 does."""
    batch = BatchSnapshot(
        round=2,
        cap=4,
        tasks=("2", "5"),
        finished=frozenset({"2"}),
        commits=("c3",),
        missing=("2",),
        landed=landed,
        filling=False,
    )
    job = ReviewJob(
        commits=("c1", "c2"), round=1, batch="b1", missing=("6",), whole=True, reviewed=reviewed
    )
    return LaneSnapshot(
        planner=PlannerSnapshot(
            paused=True, next_batch=3, batches={"b2": batch}, suggested=suggested
        ),
        jobs={"3": job},
        batches={"3": "b2"},
    )


def ended() -> tuple[TaskState, ...]:
    """:func:`tasks` with the reasons they ended, as version 4 keeps them."""
    reasons = {
        "2": {"reason": "Gave up", "reason_detail": "The task contradicts itself."},
        "3": {"reason": "Unit tests failed", "reason_detail": "1 failed, 4 passed"},
    }
    return tuple(state.model_copy(update=reasons.get(state.id, {})) for state in tasks())


def expected(
    spent: Usage = SPENT,
    states: tuple[TaskState, ...] | None = None,
    lane: LaneSnapshot | None = None,
) -> SessionRecord:
    return SessionRecord(
        version=44,
        id="s-golden",
        name="Golden session",
        created=datetime(2026, 10, 7, 9, 5, tzinfo=UTC),
        last_active=datetime(2026, 10, 17, 14, 30, tzinfo=timezone(timedelta(hours=2))),
        role_settings={"planner": Settings(model="opus", tool_access="full")},
        conversations={"planner": SavedConversation(runtime=CLAUDE, handle="conversation-1")},
        tasks=tasks() if states is None else states,
        reviews=reviews() if lane is None else lane,
        spent=spent,
        last_task=4,  # The highest of its tasks' ids, as version 32's migration seeds it.
    )


def test_a_version_1_session_file_migrates_to_having_spent_what_its_tasks_did() -> None:
    assert parse_record(SESSION_V1.read_text(encoding="utf-8")) == expected(spent=USAGE)


def test_a_version_2_session_file_migrates_to_dropping_the_planners_rounds() -> None:
    assert parse_record(SESSION_V2.read_text(encoding="utf-8")) == expected()


def test_a_version_3_session_file_migrates_to_tasks_without_reasons() -> None:
    assert parse_record(SESSION_V3.read_text(encoding="utf-8")) == expected()


def test_a_version_4_session_file_migrates_to_reviews_without_their_tasks() -> None:
    assert parse_record(SESSION_V4.read_text(encoding="utf-8")) == expected(states=ended())


def reviewing() -> SessionRecord:
    """The golden record as version 5 keeps it, its reviews naming their tasks."""
    return expected(states=ended(), lane=reviews(landed=("5",), reviewed=("1", "2")))


def test_a_version_5_session_file_migrates_to_a_planner_without_suggested_titles() -> None:
    assert parse_record(SESSION_V5.read_text(encoding="utf-8")) == reviewing()


def suggesting() -> SessionRecord:
    """The golden record as version 6 keeps it, its planner naming the titles it suggested."""
    lane = reviews(landed=("5",), reviewed=("1", "2"), suggested=frozenset({"fix the parser"}))
    return expected(states=ended(), lane=lane)


def test_a_version_6_session_file_migrates_to_a_planner_told_nothing() -> None:
    assert parse_record(SESSION_V6.read_text(encoding="utf-8")) == suggesting()


NOTE = (
    "Another record took the number of `docs/00024-a.md`, so orbit renamed it `docs/00025-a.md` "
    "in the tasks still to come. Name it `docs/00025-a.md` from now on."
)


def telling() -> SessionRecord:
    """The golden record as version 7 keeps it, with a note its planner is still to hear."""
    return suggesting().model_copy(update={"planner_notes": (NOTE,)})


def test_a_version_7_session_file_migrates_to_settings_without_effort() -> None:
    assert parse_record(SESSION_V7.read_text(encoding="utf-8")) == telling()


def with_effort(state: TaskState, effort: Effort) -> TaskState:
    """``state`` with its task's settings asking for ``effort``."""
    settings = state.task.settings.model_copy(update={"effort": effort})
    return state.model_copy(update={"task": state.task.model_copy(update={"settings": settings})})


def straining() -> SessionRecord:
    """The golden record as version 8 keeps it, its settings and its first task's with an
    effort."""
    record = telling()
    first, *others = record.tasks
    settings = Settings(model="opus", tool_access="full", effort="high")
    return record.model_copy(
        update={
            "role_settings": {"planner": settings},
            "tasks": (with_effort(first, "low"), *others),
        }
    )


def test_a_version_8_session_file_migrates_to_the_planners_settings_and_conversation() -> None:
    assert parse_record(SESSION_V8.read_text(encoding="utf-8")) == straining()


def test_a_version_8_record_without_a_conversation_migrates_to_none() -> None:
    golden = json.loads(SESSION_V8.read_text(encoding="utf-8"))
    del golden["settings"]
    golden["planner_conversation"] = None
    record = parse_record(json.dumps(golden))
    assert isinstance(record, SessionRecord)
    assert (record.conversations, record.role_settings) == ({}, {"planner": Settings()})


def conversing() -> SessionRecord:
    """The golden record as version 9 keeps it, with an architect's conversation and settings
    beside the planner's."""
    record = straining()
    architect = Settings(model="sonnet", tool_access="restricted", effort="max")
    conversation = SavedConversation(runtime=CLAUDE, handle="conversation-2")
    return record.model_copy(
        update={
            "role_settings": {**record.role_settings, "architect": architect},
            "conversations": {**record.conversations, "architect": conversation},
        }
    )


def test_a_version_9_session_file_migrates_to_conversations_on_claude() -> None:
    assert parse_record(SESSION_V9.read_text(encoding="utf-8")) == conversing()


def test_a_version_10_session_file_migrates_to_spending_no_credits() -> None:
    assert parse_record(SESSION_V10.read_text(encoding="utf-8")) == conversing()


def crediting() -> SessionRecord:
    """The golden record as version 11 keeps it, with credits in what its first task and the
    session spent."""
    record = conversing()
    first, *others = record.tasks
    credited = first.model_copy(update={"usage": first.usage + Usage(credits=0.5)})
    spent = record.spent + Usage(credits=0.75)
    return record.model_copy(update={"tasks": (credited, *others), "spent": spent})


def test_a_version_11_session_file_migrates_to_having_no_copies() -> None:
    assert parse_record(SESSION_V11.read_text(encoding="utf-8")) == crediting()


def copying() -> SessionRecord:
    """The golden record as version 12 keeps it, with the copy its architect works in."""
    last_turn = datetime(2026, 10, 17, 14, 25, tzinfo=timezone(timedelta(hours=2)))
    copy = SavedCopy(path="/repo/.git/orbit/copies/copy-1", last_turn=last_turn)
    return crediting().model_copy(update={"copies": {"architect": copy}})


def test_a_version_12_session_file_migrates_to_having_no_consultations() -> None:
    assert parse_record(SESSION_V12.read_text(encoding="utf-8")) == copying()


def consulting() -> SessionRecord:
    """The golden record as version 13 keeps it, with a consultation pending and one left."""
    pending = SavedConsultation(number=1, asker="planner", consultant="architect", title="Check X")
    left = pending.model_copy(update={"number": 2, "why": "the session was switched"})
    return copying().model_copy(update={"consultations": (pending, left)})


def test_a_version_13_session_file_migrates_to_having_spent_nothing_by_role() -> None:
    assert parse_record(SESSION_V13.read_text(encoding="utf-8")) == consulting()


def charging() -> SessionRecord:
    """The golden record as version 14 keeps it, with what the planner and the experimenter
    spent, the experimenter's consulted by the planner."""
    planner, experimenter = Usage(cost_usd=0.4), Usage(cost_usd=1.1, credits=0.5)
    return consulting().model_copy(
        update={
            "role_spent": {"planner": planner, "experimenter": experimenter},
            "caused_spent": {"planner": {"experimenter": experimenter}},
        }
    )


def test_a_version_14_session_file_migrates_to_drafts_proposed_by_no_one() -> None:
    assert parse_record(SESSION_V14.read_text(encoding="utf-8")) == charging()


def proposing() -> SessionRecord:
    """The golden record as version 15 keeps it, its draft proposed by the planner."""
    states = tuple(
        state.model_copy(update={"proposed_by": "planner"}) if state.status == "draft" else state
        for state in charging().tasks
    )
    return charging().model_copy(update={"tasks": states})


def test_a_version_15_session_file_migrates_to_drafts_no_role_edited() -> None:
    assert parse_record(SESSION_V15.read_text(encoding="utf-8")) == proposing()


def editing() -> SessionRecord:
    """The golden record as version 16 keeps it, its draft edited by the planner."""
    states = tuple(
        state.model_copy(update={"edited": True}) if state.status == "draft" else state
        for state in proposing().tasks
    )
    return proposing().model_copy(update={"tasks": states})


def test_a_version_16_session_file_migrates_to_having_asked_no_consultations() -> None:
    assert parse_record(SESSION_V16.read_text(encoding="utf-8")) == editing()


def numbering() -> SessionRecord:
    """The golden record as version 17 keeps it, having asked its two consultations."""
    return editing().model_copy(update={"last_consultation": 2})


def test_a_version_17_session_file_migrates_to_tasks_naming_no_skills() -> None:
    assert parse_record(SESSION_V17.read_text(encoding="utf-8")) == numbering()


def skilled() -> SessionRecord:
    """The golden record as version 18 keeps it, its first task naming its skills."""
    states = tuple(
        state.model_copy(
            update={"task": state.task.model_copy(update={"skills": ("python", "application")})}
        )
        if state.id == "1"
        else state
        for state in numbering().tasks
    )
    return numbering().model_copy(update={"tasks": states})


def test_a_version_18_session_file_migrates_to_super_review_tasks_from_its_trigger() -> None:
    record = parse_record(SESSION_V18.read_text(encoding="utf-8"))
    assert record == skilled()
    assert isinstance(record, SessionRecord) and record.tasks[2].origin == "super-review"


def test_a_super_review_saved_as_from_super_review_still_cant_be_edited() -> None:
    golden = json.loads(SESSION_V18.read_text(encoding="utf-8"))
    golden["tasks"][2]["task"]["role"] = "super-reviewer"
    record = parse_record(json.dumps(golden))
    assert isinstance(record, SessionRecord)
    review = record.tasks[2]
    assert (review.task.role, review.origin) == ("super-reviewer", "super-review")
    assert edit_refusal(review) == EditRefusal(
        INVALID, "Reviews can't be edited; remove it instead."
    )


def test_a_version_18_record_whose_tasks_are_not_a_list_is_left_for_validation() -> None:
    golden = json.loads(SESSION_V18.read_text(encoding="utf-8"))
    record = parse_record(json.dumps(golden | {"tasks": "none"}))
    assert isinstance(record, Unreadable) and record.reason.startswith("tasks:")


def test_a_version_19_session_file_migrates_to_reviews_keeping_no_templates() -> None:
    assert parse_record(SESSION_V19.read_text(encoding="utf-8")) == skilled()


def templated() -> SessionRecord:
    """The golden record as version 20 keeps it, its review keeping what it's rendered from."""
    values = {"trigger": "review", "commit": "c2", "landed_since": ""}
    template = ReviewTemplate("Review {commit}.\n\n{landed_since}", values)
    lane = skilled().reviews
    assert lane is not None
    return skilled().model_copy(
        update={"reviews": lane.model_copy(update={"templates": {"3": template}})}
    )


def test_a_version_20_session_file_migrates_to_its_booked_reviews_queued_as_reviews() -> None:
    record = parse_record(SESSION_V20.read_text(encoding="utf-8"))
    assert record == templated()
    assert isinstance(record, SessionRecord)
    assert [state.queued_as for state in record.tasks] == ["task", "task", "review", "task"]


def test_a_version_20_review_of_another_role_still_cant_be_edited() -> None:
    golden = json.loads(SESSION_V20.read_text(encoding="utf-8"))
    golden["tasks"][2]["task"]["role"] = "coder"
    record = parse_record(json.dumps(golden))
    assert isinstance(record, SessionRecord)
    assert edit_refusal(record.tasks[2]) == EditRefusal(
        INVALID, "Reviews can't be edited; remove it instead."
    )


def test_a_version_20_record_without_reviews_queues_every_task_as_a_task() -> None:
    golden = json.loads(SESSION_V20.read_text(encoding="utf-8"))
    record = parse_record(json.dumps(golden | {"reviews": None}))
    assert isinstance(record, SessionRecord)
    assert [state.queued_as for state in record.tasks] == ["task"] * 4
    assert edit_refusal(record.tasks[2]) is None


def test_a_version_20_record_whose_tasks_are_not_a_list_is_left_for_validation() -> None:
    golden = json.loads(SESSION_V20.read_text(encoding="utf-8"))
    record = parse_record(json.dumps(golden | {"tasks": "none"}))
    assert isinstance(record, Unreadable) and record.reason.startswith("tasks:")


def test_a_version_20_record_whose_task_is_not_an_object_is_left_for_validation() -> None:
    golden = json.loads(SESSION_V20.read_text(encoding="utf-8"))
    record = parse_record(json.dumps(golden | {"tasks": ["3", *golden["tasks"]]}))
    assert isinstance(record, Unreadable) and record.reason.startswith("tasks.0:")


def test_a_version_20_record_whose_jobs_are_not_an_object_is_left_for_validation() -> None:
    golden = json.loads(SESSION_V20.read_text(encoding="utf-8"))
    reviews = golden["reviews"] | {"jobs": ["3"]}
    record = parse_record(json.dumps(golden | {"reviews": reviews}))
    assert isinstance(record, Unreadable) and record.reason.startswith("reviews.jobs:")


def test_a_version_21_session_file_migrates_to_having_no_work_waiting() -> None:
    assert parse_record(SESSION_V21.read_text(encoding="utf-8")) == templated()


def waited() -> SessionRecord:
    """The golden record as version 22 keeps it, with its first task's work of two commits
    waiting in the tree for merges to resume."""
    done = tasks()[0]
    return templated().model_copy(update={"waiting": (SavedWaiting(state=done, count=2),)})


def test_a_version_22_session_file_migrates_to_work_waiting_whose_subjects_are_unknown() -> None:
    assert parse_record(SESSION_V22.read_text(encoding="utf-8")) == waited()


def subjected() -> SessionRecord:
    """The golden record as version 23 keeps it, with its first task's work of two commits
    waiting in the tree for merges to resume, and their subjects."""
    done = tasks()[0]
    work = SavedWaiting(state=done, count=2, subjects=("Add the parser", "Test the parser"))
    return templated().model_copy(update={"waiting": (work,)})


def test_a_version_23_session_file_migrates_to_reviews_keeping_no_groups() -> None:
    record = parse_record(SESSION_V23.read_text(encoding="utf-8"))
    assert record == subjected()
    assert isinstance(record, SessionRecord) and record.reviews is not None
    assert record.reviews.groups == {}


FINDINGS = (
    Finding(
        id="F1",
        role="bugs-reviewer",
        title="parse() drops the last line",
        body="It stops at the final newline.",
        severity="blocking",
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
    ),
)
"""The findings a lens reported, the second decided."""


def grouped() -> SessionRecord:
    """The golden record as version 24 keeps it, with a review under way of two lenses, one
    ended having reported a finding."""
    group = ReviewGroup(
        job=ReviewJob(commits=("c3",), round=0, batch=None, reviewed=("5",)),
        lenses=("3", "7"),
        ended=("3",),
        findings=FINDINGS,
    )
    lane = subjected().reviews
    assert lane is not None
    return subjected().model_copy(
        update={"reviews": lane.model_copy(update={"groups": {"b2": group}})}
    )


def test_a_version_24_session_file_migrates_to_groups_with_no_merge_passes() -> None:
    record = parse_record(SESSION_V24.read_text(encoding="utf-8"))
    assert record == grouped()
    assert isinstance(record, SessionRecord) and record.reviews is not None
    assert record.reviews.groups["b2"].merges == ()
    assert record.reviews.severities == {}


def test_a_version_24_group_that_raised_reviews_finished_has_its_other_tasks_as_merges() -> None:
    golden = json.loads(SESSION_V24.read_text(encoding="utf-8"))
    golden["reviews"]["groups"]["b2"]["stage"] = "merging"
    golden["reviews"]["batches"] |= {"8": "b2", "9": "b1"}
    record = parse_record(json.dumps(golden))
    assert isinstance(record, SessionRecord) and record.reviews is not None
    assert record.reviews.groups["b2"].merges == ("8",)


def test_a_version_24_record_whose_groups_cant_be_read_is_left_to_validation() -> None:
    golden = json.loads(SESSION_V24.read_text(encoding="utf-8"))
    golden["reviews"]["groups"] = ["b2"]
    record = parse_record(json.dumps(golden))
    assert isinstance(record, Unreadable) and record.reason.startswith("reviews.groups:")


def test_a_version_24_group_whose_lenses_cant_be_read_is_left_to_validation() -> None:
    golden = json.loads(SESSION_V24.read_text(encoding="utf-8"))
    golden["reviews"]["groups"]["b2"] |= {"stage": "merging", "lenses": 3}
    record = parse_record(json.dumps(golden))
    assert isinstance(record, Unreadable) and record.reason.startswith("reviews.groups.b2.lenses:")


def test_a_version_24_record_without_reviews_migrates_as_it_is() -> None:
    golden = json.loads(SESSION_V24.read_text(encoding="utf-8"))
    golden["reviews"] = None
    record = parse_record(json.dumps(golden))
    assert isinstance(record, SessionRecord) and record.reviews is None


def merging() -> SessionRecord:
    """The golden record as version 25 keeps it: its review's merge pass, task 8, filed F1 as
    task 9, at blocking."""
    record = grouped()
    lane = record.reviews
    assert lane is not None
    group = replace(
        lane.groups["b2"],
        stage="merging",
        merges=("8",),
        findings=(replace(FINDINGS[0], outcome="filed", task="9"), FINDINGS[1]),
    )
    merged = lane.model_copy(update={"groups": {"b2": group}, "severities": {"9": "blocking"}})
    return record.model_copy(update={"reviews": merged})


def test_a_version_25_session_file_without_reviews_waiting_migrates_as_it_is() -> None:
    assert parse_record(SESSION_V25.read_text(encoding="utf-8")) == merging()


def v25_with(**task: object) -> dict[str, Any]:
    """The version 25 golden record, its task 3, a review orbit queued, as ``task`` says."""
    golden: dict[str, Any] = json.loads(SESSION_V25.read_text(encoding="utf-8"))
    golden["tasks"][2] |= task
    return golden


def test_a_version_25_review_still_to_start_is_cancelled_as_queued_before_lens_reviewers() -> None:
    record = parse_record(json.dumps(v25_with(status="pending", reason="", reason_detail="")))
    assert isinstance(record, SessionRecord)
    review = record.tasks[2]
    assert (review.status, review.reason, review.reason_detail) == (
        "cancelled",
        QUEUED_BEFORE_LENSES,
        "",
    )
    assert record.tasks[:2] == merging().tasks[:2]
    assert record.tasks[3:] == merging().tasks[3:]


def test_a_version_25_review_with_no_status_saved_is_pending_so_cancelled() -> None:
    golden = v25_with()
    del golden["tasks"][2]["status"]
    record = parse_record(json.dumps(golden))
    assert isinstance(record, SessionRecord) and record.tasks[2].status == "cancelled"


@pytest.mark.parametrize("status", ["running", "verifying", "completed", "unverified"])
def test_a_version_25_review_running_or_ended_is_left_as_it_was(status: str) -> None:
    record = parse_record(json.dumps(v25_with(status=status)))
    assert isinstance(record, SessionRecord) and record.tasks[2].status == status


def test_a_version_25_task_still_to_start_that_isnt_a_review_is_left_as_it_was() -> None:
    golden = json.loads(SESSION_V25.read_text(encoding="utf-8"))
    golden["tasks"][1] |= {"status": "pending"}
    record = parse_record(json.dumps(golden))
    assert isinstance(record, SessionRecord) and record.tasks[1].status == "pending"


def test_a_version_25_record_whose_tasks_cant_be_read_is_left_to_validation() -> None:
    golden = json.loads(SESSION_V25.read_text(encoding="utf-8"))
    golden["tasks"] = {"3": "pending"}
    record = parse_record(json.dumps(golden))
    assert isinstance(record, Unreadable) and record.reason.startswith("tasks:")


def test_a_version_25_task_that_isnt_an_object_is_left_to_validation() -> None:
    golden = json.loads(SESSION_V25.read_text(encoding="utf-8"))
    golden["tasks"].append("pending")
    record = parse_record(json.dumps(golden))
    assert isinstance(record, Unreadable) and record.reason.startswith("tasks.4:")


def test_a_version_26_session_file_migrates_with_its_reviews_of_no_set() -> None:
    assert parse_record(SESSION_V26.read_text(encoding="utf-8")) == merging()


def test_a_version_27_session_file_migrates_to_the_levels_its_tool_access_gives() -> None:
    assert parse_record(SESSION_V27.read_text(encoding="utf-8")) == merging()


def test_a_version_27_setting_with_tool_access_off_loads_at_no_level_without_web() -> None:
    record = parse_record(SESSION_V27.read_text(encoding="utf-8"))
    assert isinstance(record, SessionRecord)
    settings = record.tasks[0].task.settings
    assert (settings.workspace_level, settings.web) == ("none", False)


@pytest.mark.parametrize(
    ("access", "level", "web"),
    [("off", "none", False), ("restricted", "read", True), ("full", "shell", True)],
)
def test_a_version_27_roles_settings_migrate_to_the_level_and_web_their_tool_access_gives(
    access: ToolAccess, level: WorkspaceLevel, web: bool
) -> None:
    golden = json.loads(SESSION_V27.read_text(encoding="utf-8"))
    golden["role_settings"]["planner"]["tool_access"] = access
    record = parse_record(json.dumps(golden))
    assert isinstance(record, SessionRecord)
    planner = record.role_settings["planner"]
    assert (planner.workspace_level, planner.web, planner.tool_access) == (level, web, access)


@pytest.mark.parametrize(
    ("part", "value"),
    [("role_settings", []), ("tasks", {}), ("waiting", {})],
)
def test_a_version_27_record_whose_settings_cant_be_found_is_left_to_validation(
    part: str, value: object
) -> None:
    golden = json.loads(SESSION_V27.read_text(encoding="utf-8"))
    golden[part] = value
    record = parse_record(json.dumps(golden))
    assert isinstance(record, Unreadable) and record.reason.startswith(f"{part}:")


@pytest.mark.parametrize(
    "mangle",
    [
        lambda golden: golden["tasks"].__setitem__(0, "a task"),
        lambda golden: golden["tasks"][0].__setitem__("task", "a spec"),
        lambda golden: golden["waiting"].__setitem__(0, "work"),
        lambda golden: golden["waiting"][0].pop("state"),
        lambda golden: golden["role_settings"].__setitem__("planner", "settings"),
    ],
)
def test_a_version_27_part_that_isnt_an_object_is_left_to_validation(
    mangle: Callable[[dict[str, Any]], None],
) -> None:
    golden = json.loads(SESSION_V27.read_text(encoding="utf-8"))
    mangle(golden)
    assert isinstance(parse_record(json.dumps(golden)), Unreadable)


def test_a_version_27_task_saved_without_settings_has_the_default_ones() -> None:
    golden = json.loads(SESSION_V27.read_text(encoding="utf-8"))
    del golden["tasks"][0]["task"]["settings"]
    record = parse_record(json.dumps(golden))
    assert isinstance(record, SessionRecord)
    assert record.tasks[0].task.settings == Settings()


def test_a_version_28_session_file_migrates_to_having_held_no_tool_calls() -> None:
    record = parse_record(SESSION_V28.read_text(encoding="utf-8"))
    assert record == merging()
    assert isinstance(record, SessionRecord) and record.last_tool_call == 0


def holding_calls() -> SessionRecord:
    """The golden record as version 29 keeps it, having held three of its agents' calls."""
    return merging().model_copy(update={"last_tool_call": 3})


def test_a_version_29_session_file_migrates_to_the_same_record() -> None:
    assert parse_record(SESSION_V29.read_text(encoding="utf-8")) == holding_calls()


def test_a_version_30_session_file_migrates_to_the_same_record() -> None:
    assert parse_record(SESSION_V30.read_text(encoding="utf-8")) == holding_calls()


def test_a_version_31_session_file_migrates_to_the_highest_task_id_as_the_last() -> None:
    record = parse_record(SESSION_V31.read_text(encoding="utf-8"))
    assert record == holding_calls()
    assert isinstance(record, SessionRecord) and record.last_task == 4


def test_a_version_31_session_without_tasks_migrates_to_no_last_task() -> None:
    golden = json.loads(SESSION_V31.read_text(encoding="utf-8"))
    del golden["tasks"]
    record = parse_record(json.dumps(golden))
    assert isinstance(record, SessionRecord) and record.last_task == 0


def test_a_version_31_sessions_last_task_skips_ids_that_arent_numbers() -> None:
    golden = json.loads(SESSION_V31.read_text(encoding="utf-8"))
    golden["tasks"][3]["id"] = "draft-9"
    record = parse_record(json.dumps(golden))
    assert isinstance(record, SessionRecord) and record.last_task == 3


@pytest.mark.parametrize("tasks", ["no list", ["no task"], [{"id": 7}]])
def test_a_version_31_sessions_tasks_that_cant_be_read_are_left_to_validation(
    tasks: object,
) -> None:
    golden = json.loads(SESSION_V31.read_text(encoding="utf-8"))
    golden["tasks"] = tasks
    assert isinstance(parse_record(json.dumps(golden)), Unreadable)


def removing() -> SessionRecord:
    """The golden record as version 32 keeps it, having handed out ids up to 7 to tasks since
    removed."""
    return holding_calls().model_copy(update={"last_task": 7})


def test_a_version_32_session_file_migrates_to_no_planner_depth() -> None:
    record = parse_record(SESSION_V32.read_text(encoding="utf-8"))
    assert record == removing()
    assert isinstance(record, SessionRecord) and record.planner_depth is None


def picking_depth() -> SessionRecord:
    """The golden record as version 33 keeps it, having picked the product depth for the
    planner."""
    return removing().model_copy(update={"planner_depth": "product"})


def test_a_version_33_session_file_migrates_to_the_same_record_its_tasks_held_in_it() -> None:
    assert parse_record(SESSION_V33.read_text(encoding="utf-8")) == picking_depth()


def golden_rows(fixture: Path = SESSION_V44) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The ``fixture``, of version 34 on, by default the latest: the record, and its tasks'
    rows."""
    golden = json.loads(fixture.read_text(encoding="utf-8"))
    return golden["record"], golden["tasks"]


def read_golden(fixture: Path, record: dict[str, Any]) -> SessionRecord | Unreadable:
    """``record`` in place of the one ``fixture``, of version 34 on, holds, read with the
    fixture's tasks' rows."""
    _, rows = golden_rows(fixture)
    return parse_record(json.dumps(record), [json.dumps(row) for row in rows])


def test_a_version_34_session_reads_as_its_record_holding_its_tasks_rows() -> None:
    record, _ = golden_rows(SESSION_V34)
    assert read_golden(SESSION_V34, record) == picking_depth()


def test_a_version_34_session_without_a_depth_note_migrates_to_a_depth_heard_unknown() -> None:
    record = read_golden(SESSION_V34, golden_rows(SESSION_V34)[0])
    assert isinstance(record, SessionRecord)
    assert record.planner_depth_notes == SavedDepthNotes()


def test_a_version_34_sessions_last_depth_note_migrates_to_pending_from_the_depth_it_names() -> (
    None
):
    first, last = word_depth_note("technical", "product"), word_depth_note("behaviour", "technical")
    record, _ = golden_rows(SESSION_V34)
    read = read_golden(SESSION_V34, record | {"planner_notes": [first, NOTE, last, "Moved."]})
    assert isinstance(read, SessionRecord)
    assert read.planner_notes == (first, NOTE, last, "Moved.")
    assert read.planner_depth_notes == SavedDepthNotes(heard="behaviour", pending=last)


def test_a_version_34_record_whose_notes_arent_a_list_is_left_to_validation() -> None:
    record, _ = golden_rows(SESSION_V34)
    read = read_golden(SESSION_V34, record | {"planner_notes": "Moved."})
    assert isinstance(read, Unreadable) and read.reason.startswith("planner_notes:")


DEPTH_NOTE = (
    "The user changed your depth from behaviour to product: from now on, ask as the Depth "
    "section of your instructions says. Decisions already made stand."
)
"""The note of a change of the planner's depth as the version 35 fixture saves it pending."""


def noting_depth() -> SessionRecord:
    """The golden record as version 35 keeps it, its planner having heard the behaviour depth,
    with the note of a change to product pending after the note it was told before."""
    record = picking_depth()
    return record.model_copy(
        update={
            "planner_notes": (*record.planner_notes, DEPTH_NOTE),
            "planner_depth_notes": SavedDepthNotes(heard="behaviour", pending=DEPTH_NOTE),
        }
    )


def test_a_version_35_session_migrates_to_the_same_record() -> None:
    record, _ = golden_rows(SESSION_V35)
    assert read_golden(SESSION_V35, record) == noting_depth()


def test_a_version_35_session_restores_its_planners_notes_and_depth_heard_as_saved() -> None:
    record, _ = golden_rows(SESSION_V35)
    read = read_golden(SESSION_V35, record)
    assert isinstance(read, SessionRecord)
    assert load_planner_notes(read) == PlannerNotes(
        (NOTE, DEPTH_NOTE), DepthNotes("behaviour", DEPTH_NOTE)
    )


def test_a_version_35_session_restores_the_same_whatever_a_depth_note_is_worded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("orbit.agent.domain.sessions.word_depth_note", lambda heard, depth: NOTE)
    record, _ = golden_rows(SESSION_V35)
    read = read_golden(SESSION_V35, record)
    assert isinstance(read, SessionRecord)
    assert load_planner_notes(read).depth == DepthNotes("behaviour", DEPTH_NOTE)


def test_a_record_whose_pending_depth_note_isnt_among_its_notes_is_unreadable() -> None:
    record, _ = golden_rows(SESSION_V35)
    read = read_golden(SESSION_V35, record | {"planner_notes": [NOTE]})
    assert isinstance(read, Unreadable)
    assert read.reason.endswith("the planner's pending depth note isn't among its notes")
    assert read.reason.startswith("planner_depth_notes:")


def test_a_record_with_a_pending_depth_note_but_no_depth_heard_is_unreadable() -> None:
    record, _ = golden_rows(SESSION_V35)
    notes = {"heard": None, "pending": DEPTH_NOTE}
    read = read_golden(SESSION_V35, record | {"planner_depth_notes": notes})
    assert isinstance(read, Unreadable)
    assert read.reason.startswith("planner_depth_notes:")
    assert read.reason.endswith("a pending depth note needs the depth heard")


AUTONOMOUS_NOTE = (
    "The user changed your depth from behaviour to autonomous: from now on, ask as the Depth "
    "section of your instructions says. Decisions already made stand."
)
"""The note of a change of the planner's depth as the version 36 fixture saves it pending."""


def going_autonomous() -> SessionRecord:
    """The golden record as version 36 keeps it, having picked the autonomous depth for the
    planner, which has heard the behaviour depth, the note of the change pending."""
    record = picking_depth()
    return record.model_copy(
        update={
            "planner_depth": "autonomous",
            "planner_notes": (*record.planner_notes, AUTONOMOUS_NOTE),
            "planner_depth_notes": SavedDepthNotes(heard="behaviour", pending=AUTONOMOUS_NOTE),
        }
    )


def test_a_version_36_session_migrates_to_the_same_record() -> None:
    record, _ = golden_rows(SESSION_V36)
    assert read_golden(SESSION_V36, record) == going_autonomous()


AUTO_NOTE = (
    "The user changed your depth from behaviour to auto: from now on, ask as the Depth "
    "section of your instructions says. Decisions already made stand."
)
"""The note of a change of the planner's depth as the version 37 fixture saves it pending."""


def going_auto() -> SessionRecord:
    """The golden record as version 37 keeps it, having picked the auto depth for the planner,
    which has heard the behaviour depth, the note of the change pending."""
    record = picking_depth()
    return record.model_copy(
        update={
            "planner_depth": "auto",
            "planner_notes": (*record.planner_notes, AUTO_NOTE),
            "planner_depth_notes": SavedDepthNotes(heard="behaviour", pending=AUTO_NOTE),
        }
    )


def test_a_version_37_session_migrates_to_the_same_record_with_no_auto_state() -> None:
    record, _ = golden_rows(SESSION_V37)
    read = read_golden(SESSION_V37, record)
    assert read == going_auto()
    assert isinstance(read, SessionRecord) and read.autopilot is None


def running_auto() -> SessionRecord:
    """The golden record as version 38 keeps it, at the auto depth with a phase's wake-up armed
    on task 3 after two phases, one in a row, and a cut-off turn's draft, task 4, carried."""
    autopilot = SavedAutopilot(finished=2, in_a_row=1, armed=("3",), carried=("4",))
    return going_auto().model_copy(update={"autopilot": autopilot})


def test_a_version_38_session_reads_as_its_record_with_its_auto_state() -> None:
    record, _ = golden_rows(SESSION_V38)
    assert read_golden(SESSION_V38, record) == running_auto()


def test_a_version_38_sessions_tasks_migrate_to_saying_no_merge() -> None:
    record, _ = golden_rows(SESSION_V38)
    read = read_golden(SESSION_V38, record)
    assert isinstance(read, SessionRecord)
    assert [state.merge for state in read.tasks] == [None, None, None, None]


def landing_work() -> SessionRecord:
    """The golden record as version 39 keeps it, as version 38 does but with its completed
    task's work merged."""
    record = running_auto()
    states = tuple(
        state.model_copy(update={"merge": "merged"}) if state.id == "1" else state
        for state in record.tasks
    )
    return record.model_copy(update={"tasks": states})


def test_a_version_39_session_reads_as_its_record_with_its_tasks_merges() -> None:
    record, _ = golden_rows(SESSION_V39)
    assert read_golden(SESSION_V39, record) == landing_work()


def test_a_version_39_sessions_tasks_migrate_to_no_reviews_findings_commit_or_times() -> None:
    record, _ = golden_rows(SESSION_V39)
    read = read_golden(SESSION_V39, record)
    assert isinstance(read, SessionRecord)
    assert {(t.reviewed, t.findings, t.commit) for t in read.tasks} == {((), (), None)}
    assert {
        (t.started_at, t.ended_at, t.verify_started_at, t.verify_ended_at) for t in read.tasks
    } == {(None, None, None, None)}


def reviewing_work() -> SessionRecord:
    """The golden record as version 40 keeps it, as version 39 does but with its completed task
    reviewing two others, holding a filed blocking finding and a dismissed one, landed as a
    commit, and timed."""
    record = landing_work()
    findings = (
        FindingState(
            id="f1", title="Fix the crash", lens="bugs-reviewer", blocking=True, outcome="filed"
        ),
        FindingState(
            id="f2", title="Rename it", lens="bugs-reviewer", outcome="dismissed", reason="Fine"
        ),
    )
    update = {
        "reviewed": ("2", "3"),
        "findings": findings,
        "commit": "1a2b3c4d",
        "started_at": datetime(2026, 12, 9, 9, 0, tzinfo=UTC),
        "ended_at": datetime(2026, 12, 9, 9, 10, tzinfo=UTC),
        "verify_started_at": datetime(2026, 12, 9, 9, 5, tzinfo=UTC),
        "verify_ended_at": datetime(2026, 12, 9, 9, 8, tzinfo=UTC),
    }
    states = tuple(
        state.model_copy(update=update) if state.id == "1" else state for state in record.tasks
    )
    return record.model_copy(update={"tasks": states})


def test_a_version_40_session_reads_as_its_record_with_its_tasks_reviews_and_times() -> None:
    record, _ = golden_rows(SESSION_V40)
    assert read_golden(SESSION_V40, record) == reviewing_work()


def test_a_version_40_sessions_findings_migrate_reported_in_no_task() -> None:
    record, _ = golden_rows(SESSION_V40)
    read = read_golden(SESSION_V40, record)
    assert isinstance(read, SessionRecord) and read.reviews is not None
    assert [f.reported_in for f in read.reviews.groups["b2"].findings] == [None, None]


def reporting_work() -> SessionRecord:
    """The golden record as version 41 keeps it, as version 40 does but with its review's
    findings reported in its lens task 3."""
    record = reviewing_work()
    lane = record.reviews
    assert lane is not None
    group = lane.groups["b2"]
    findings = tuple(replace(finding, reported_in="3") for finding in group.findings)
    groups = {"b2": replace(group, findings=findings)}
    return record.model_copy(update={"reviews": lane.model_copy(update={"groups": groups})})


def test_a_version_41_session_reads_as_its_record_with_where_its_findings_were_reported() -> None:
    record, _ = golden_rows(SESSION_V41)
    assert read_golden(SESSION_V41, record) == reporting_work()


def test_a_version_41_session_migrates_to_no_task_waiting_for_the_habitat() -> None:
    record, _ = golden_rows(SESSION_V41)
    read = read_golden(SESSION_V41, record)
    assert isinstance(read, SessionRecord) and read.habitat_wait is None


def waiting_for_the_habitat() -> SessionRecord:
    """The golden record as version 42 keeps it, as version 41 does but with its task 2
    waiting for the habitat to gain protoc and postgres."""
    wait = SavedHabitatWait(
        task_id="2", needs=("protoc", "postgres"), asks=1, digest="sha256:slice-1"
    )
    return reporting_work().model_copy(update={"habitat_wait": wait})


def test_a_version_42_session_reads_as_its_record_with_its_task_waiting_for_the_habitat() -> None:
    record, _ = golden_rows(SESSION_V42)
    read = read_golden(SESSION_V42, record)
    assert read == waiting_for_the_habitat()
    assert isinstance(read, SessionRecord)
    assert load_habitat_wait(read) == HabitatWait("2", ("protoc", "postgres"), 1, "sha256:slice-1")


ASKED_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
"""When the habitat was last proven as the version 43 fixture's task last asked for it."""


def asking_again() -> SessionRecord:
    """The golden record as version 43 keeps it, as version 42 does but with its task 2 having
    asked twice, the habitat last proven at :data:`ASKED_AT` as it did."""
    wait = SavedHabitatWait(
        task_id="2",
        needs=("protoc", "postgres"),
        asks=2,
        digest="sha256:slice-1",
        proven_at=ASKED_AT,
    )
    return waiting_for_the_habitat().model_copy(update={"habitat_wait": wait})


def test_a_version_42_session_migrates_to_a_wait_with_no_proof_known() -> None:
    record, _ = golden_rows(SESSION_V42)
    read = read_golden(SESSION_V42, record)
    assert isinstance(read, SessionRecord) and read.habitat_wait is not None
    assert read.habitat_wait.proven_at is None


def test_a_version_43_session_reads_as_its_record_with_when_the_habitat_was_proven() -> None:
    record, _ = golden_rows(SESSION_V43)
    read = read_golden(SESSION_V43, record)
    assert read == asking_again()
    assert isinstance(read, SessionRecord)
    wait = HabitatWait("2", ("protoc", "postgres"), 2, "sha256:slice-1", proven_at=ASKED_AT)
    assert load_habitat_wait(read) == wait


def parking_work() -> SessionRecord:
    """The golden record as version 44 keeps it, as version 43 does but with its task 6's work
    parked for the pair p1, its two commits kept on their set-aside ref."""
    [waiting] = asking_again().waiting
    parked = SavedParked(
        task_id="6",
        pair_id="p1",
        state=waiting.state.model_copy(update={"id": "6"}),
        start="a1",
        tip="a3",
        base="b1",
        subjects=("Add the parser", "Test the parser"),
        ref="refs/orbit/set-aside/a3",
    )
    return asking_again().model_copy(update={"parked": (parked,)})


def test_a_version_43_session_migrates_to_no_work_parked() -> None:
    record, _ = golden_rows(SESSION_V43)
    read = read_golden(SESSION_V43, record)
    assert isinstance(read, SessionRecord) and read.parked == ()


def test_a_version_44_session_reads_as_its_record_with_its_paired_work_parked() -> None:
    record, _ = golden_rows()
    assert read_golden(SESSION_V44, record) == parking_work()


def test_a_session_record_is_written_in_the_version_44_format_its_tasks_in_rows() -> None:
    record = parking_work()
    written = json.loads(record_json(record)), [json.loads(task_json(t)) for t in record.tasks]
    assert written == golden_rows(), BUMP.format(fixture=SESSION_V44.name)


def test_a_wait_for_the_habitat_saves_and_loads_as_it_was() -> None:
    wait = HabitatWait("3", ("ffmpeg",), 2, None, "rerunning", ASKED_AT)
    record = waiting_for_the_habitat().model_copy(update={"habitat_wait": save_habitat_wait(wait)})
    assert load_habitat_wait(record) == wait
    assert save_habitat_wait(None) is None


def test_a_version_34_record_holds_the_tasks_of_its_rows_not_its_own() -> None:
    record, rows = golden_rows(SESSION_V34)
    read = parse_record(json.dumps(record | {"tasks": rows}), [json.dumps(rows[1])])
    assert isinstance(read, SessionRecord) and [t.id for t in read.tasks] == ["2"]


def test_a_version_33_record_holds_its_own_tasks_whatever_rows_it_has() -> None:
    _, rows = golden_rows()
    read = parse_record(SESSION_V33.read_text(encoding="utf-8"), [json.dumps(rows[1])])
    assert read == picking_depth()


def test_a_record_with_a_task_row_that_isnt_json_is_unreadable() -> None:
    record, _ = golden_rows()
    read = parse_record(json.dumps(record), ["{not json"])
    assert isinstance(read, Unreadable) and read.reason.startswith("a task's row isn't JSON:")


def test_a_review_of_a_sets_report_reads_back_as_it_was_written() -> None:
    record = merging()
    lane = record.reviews
    assert lane is not None
    job = ReviewJob(commits=("c9",), round=0, batch=None, check_set="mutation")
    reported = record.model_copy(update={"reviews": lane.model_copy(update={"jobs": {"8": job}})})
    assert reread(reported) == reported


def test_a_record_with_work_waiting_of_no_commits_is_unreadable() -> None:
    golden, _ = golden_rows()
    golden["waiting"][0]["count"] = 0
    record = parse_record(json.dumps(golden))
    assert isinstance(record, Unreadable) and record.reason.startswith("waiting.0.count:")


def test_a_version_1_review_count_reads_as_its_count_with_no_last_super_commit() -> None:
    assert parse_review_count(REVIEW_COUNT_V1) == SuperReviewCount(7)


def test_a_review_count_is_written_in_the_version_1_format() -> None:
    written = json.loads(review_count_json(7))
    assert written == json.loads(REVIEW_COUNT_V1), COUNT_CHANGED
