from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from orbit.agent.application.ports import ReadFailed, SavedTasks, SessionStore
from orbit.agent.domain.finding_list import Landing
from orbit.agent.domain.replay import LogPage, PagedRole, PageLimit, measure_event
from orbit.agent.domain.sessions import SessionRecord, Unreadable
from orbit.agent.external.sqlite_log import ROLE_SCAN_ROWS
from orbit.protocol import (
    BusyChanged,
    EventEnvelope,
    TaskChanged,
    TasksChanged,
    TaskSpec,
    TaskState,
    VerificationChanged,
)
from tests.agent_fakes import FakeStore, by_count, notice, reasoning, strip_page_sizes, strip_sizes
from tests.role_events import (
    CODER_AGENT,
    PLANNER_AGENT,
    answered,
    approval_asked,
    asked,
    reset,
    said,
    sent_to,
    started,
    thought,
)
from tests.store_views import WHEN, Opener, database, record


@dataclass(frozen=True)
class Subject:
    """A ``store`` under test, how to ``spoil`` a session saved in it, leaving its record
    unreadable, and how to ``break_down`` its database, leaving its log unreadable."""

    store: SessionStore
    spoil: Callable[[str], None]
    break_down: Callable[[], Awaitable[None]]
    spoil_tasks: Callable[[str], None]


def fake_subject() -> Subject:
    store = FakeStore()

    def spoil(session_id: str) -> None:
        store.broken[session_id] = "it isn't JSON"

    async def break_down() -> None:
        store.after_failure = store.bounds_failure = "database is locked"

    return Subject(store, spoil, break_down, spoil)


async def sqlite_subject(open_store: Opener, state: Path, workspace: Path) -> Subject:
    store = await open_store(workspace)

    def spoil(session_id: str) -> None:
        with database(state) as connection:
            connection.execute("UPDATE sessions SET record = '{oops' WHERE id = ?", (session_id,))

    def spoil_tasks(session_id: str) -> None:
        with database(state) as connection:
            connection.execute(
                "UPDATE session_tasks SET task = '{oops' WHERE session_id = ?", (session_id,)
            )

    return Subject(store, spoil, store.close, spoil_tasks)


@pytest.fixture(params=["fake", "sqlite"])
async def subject(
    request: pytest.FixtureRequest, open_store: Opener, state: Path, workspace: Path
) -> Subject:
    if request.param == "fake":
        return fake_subject()
    return await sqlite_subject(open_store, state, workspace)


async def test_a_reserved_seq_raises_the_mark(subject: Subject) -> None:
    store = subject.store
    await store.append("a", [notice(3)])
    await store.reserve(10)
    assert store.max_seq() == 10
    assert await store.latest_seq() == 10


async def test_a_reservation_below_the_mark_leaves_it(subject: Subject) -> None:
    store = subject.store
    await store.append("a", [notice(30)])
    await store.reserve(10)
    assert store.max_seq() == 30


async def test_deleting_a_session_removes_its_events_and_counts_them_as_anothers(
    subject: Subject,
) -> None:
    store = subject.store
    await store.save(record("a"))
    await store.append("b", [notice(1, "b")])
    await store.append("a", [notice(2), notice(3)])
    await store.delete("a")
    assert strip_sizes(await store.read_recent_events("a", by_count(10))) == []
    assert await store.read_events_after("a", 0) == []
    bounds = await store.read_log_bounds("b", 1)
    assert bounds is not None and bounds.others_seq == 3
    assert store.max_seq() == 3


async def test_forgetting_a_session_removes_its_events_and_counts_them_as_anothers(
    subject: Subject,
) -> None:
    store = subject.store
    await store.append("b", [notice(1, "b")])
    await store.append("a", [notice(2), notice(3)])
    await store.forget("a")
    assert strip_sizes(await store.read_recent_events("a", by_count(10))) == []
    bounds = await store.read_log_bounds("b", 1)
    assert bounds is not None and bounds.others_seq == 3
    assert store.max_seq() == 3


async def test_a_session_appended_after_another_was_forgotten_still_counts_it(
    subject: Subject,
) -> None:
    store = subject.store
    await store.append("a", [notice(5)])
    await store.forget("a")
    await store.append("b", [notice(6, "b")])
    bounds = await store.read_log_bounds("b", 6)
    assert bounds is not None
    assert (bounds.first_seq, bounds.others_seq, bounds.own_seq) == (6, 5, 6)


async def test_a_missing_session_is_unreadable(subject: Subject) -> None:
    assert isinstance(await subject.store.load("abc"), Unreadable)


async def test_a_broken_session_is_unreadable(subject: Subject) -> None:
    await subject.store.save(record("abc"))
    subject.spoil("abc")
    assert isinstance(await subject.store.load("abc"), Unreadable)


def with_tasks(session_id: str, *task_ids: str) -> SessionRecord:
    tasks = tuple(TaskState(id=i, task=TaskSpec(prompt=f"Add {i}.")) for i in task_ids)
    return record(session_id).model_copy(update={"tasks": tasks})


async def test_task_states_are_each_other_sessions_tasks_in_order_by_id(subject: Subject) -> None:
    store = subject.store
    saved = [with_tasks("c", "2", "1"), with_tasks("a", "3"), with_tasks("open", "4")]
    for each in [*saved, record("empty")]:
        await store.save(each)
    listed = await store.list_task_states("open", None)
    assert listed == [SavedTasks("a", saved[1].tasks), SavedTasks("c", saved[0].tasks)]


def active_at(when: datetime, session_id: str, *task_ids: str) -> SessionRecord:
    return with_tasks(session_id, *task_ids).model_copy(update={"last_active": when})


async def test_task_states_after_a_cutoff_are_only_those_of_sessions_active_after_it(
    subject: Subject,
) -> None:
    store = subject.store
    local = timezone(timedelta(hours=-5))
    old = active_at(WHEN - timedelta(hours=2), "old", "1")
    recent = active_at((WHEN + timedelta(minutes=1)).astimezone(local), "recent", "2")
    for each in [old, recent, active_at(WHEN + timedelta(hours=1), "open", "3")]:
        await store.save(each)
    assert await store.list_task_states("open", WHEN) == [SavedTasks("recent", recent.tasks)]
    assert [s.id for s in await store.list_task_states("open", None)] == ["old", "recent"]


async def test_task_states_after_a_cutoff_include_sessions_active_in_its_millisecond(
    subject: Subject,
) -> None:
    store = subject.store
    at_cutoff = active_at(WHEN, "at", "1")
    within = active_at(WHEN + timedelta(microseconds=500), "within", "2")
    for each in [at_cutoff, within, active_at(WHEN - timedelta(milliseconds=1), "before", "3")]:
        await store.save(each)
    assert await store.list_task_states("open", WHEN) == [
        SavedTasks("at", at_cutoff.tasks),
        SavedTasks("within", within.tasks),
    ]


def landed(session_id: str, commit: str, ended_at: datetime | None) -> SessionRecord:
    state = TaskState(id="1", task=TaskSpec(prompt="Add it."), commit=commit, ended_at=ended_at)
    return record(session_id).model_copy(update={"tasks": (state,)})


async def test_landings_are_other_sessions_tasks_landed_as_the_prefix_with_an_end_time(
    subject: Subject,
) -> None:
    store = subject.store
    local = timezone(timedelta(hours=2))
    for each in [
        landed("a", "abc1234", WHEN.astimezone(local)),
        landed("b", "abd5678", WHEN),
        landed("c", "abc9999", None),
        landed("open", "abc0000", WHEN),
    ]:
        await store.save(each)
    assert await store.list_landings("open", "abc") == [Landing("abc1234", WHEN)]


async def test_landings_match_a_prefix_with_characters_json_escapes(subject: Subject) -> None:
    store = subject.store
    commit = 'a"b\\c\té1'
    await store.save(landed("a", commit, WHEN))
    assert await store.list_landings("open", commit[:6]) == [Landing(commit, WHEN)]


async def test_landings_leave_out_a_session_whose_task_rows_cant_be_read(subject: Subject) -> None:
    store = subject.store
    await store.save(landed("a", "abc1234", WHEN))
    await store.save(landed("b", "abc1234", WHEN))
    subject.spoil_tasks("b")
    assert await store.list_landings("open", "abc1") == [Landing("abc1234", WHEN)]


async def test_a_session_with_an_unreadable_task_row_has_unreadable_task_states(
    subject: Subject,
) -> None:
    store = subject.store
    await store.save(with_tasks("a", "1"))
    await store.save(with_tasks("b", "2"))
    subject.spoil_tasks("b")
    [first, second] = await store.list_task_states("open", None)
    assert first == SavedTasks("a", with_tasks("a", "1").tasks)
    assert second.id == "b" and isinstance(second.tasks, Unreadable)


async def test_appending_skips_the_events_held_already(subject: Subject) -> None:
    store = subject.store
    await store.append("a", [notice(1), notice(2)])
    assert await store.append("a", [notice(2), notice(3)]) == 1
    assert strip_sizes(await store.read_recent_events("a", by_count(10))) == [
        notice(1),
        notice(2),
        notice(3),
    ]


async def test_recent_events_leave_out_hidden_ones_and_count_only_those_shown(
    subject: Subject,
) -> None:
    store = subject.store
    await store.append("a", [_mixed(seq) for seq in range(1, 7)])
    assert strip_sizes(await store.read_recent_events("a", by_count(3))) == [
        notice(1),
        notice(3),
        notice(5),
    ]


async def test_events_before_a_seq_leave_out_hidden_ones_and_count_only_those_shown(
    subject: Subject,
) -> None:
    store = subject.store
    await store.append("a", [_mixed(seq) for seq in range(1, 8)])
    assert strip_page_sizes(await store.read_events_before("a", 7, by_count(2))) == LogPage(
        (notice(3), notice(5)), 3
    )


async def test_events_before_a_seq_with_only_hidden_ones_earlier_say_none_remain(
    subject: Subject,
) -> None:
    store = subject.store
    await store.append("a", [reasoning(1), reasoning(2), notice(3), reasoning(4)])
    assert strip_page_sizes(await store.read_events_before("a", 5, by_count(1))) == LogPage(
        (notice(3),)
    )


STATE_CHANGES = [
    EventEnvelope(seq=2, session="a", payload=TasksChanged(tasks=())),
    EventEnvelope(
        seq=3,
        session="a",
        payload=TaskChanged(task=TaskState(id="1", task=TaskSpec(prompt="Go"), status="pending")),
    ),
    EventEnvelope(seq=4, session="a", payload=VerificationChanged(steps=())),
    EventEnvelope(seq=5, session="a", payload=BusyChanged(busy=True)),
]


async def test_the_transcript_and_a_page_leave_out_the_changes_of_state_a_snapshot_holds(
    subject: Subject,
) -> None:
    store = subject.store
    await store.append("a", [notice(1), *STATE_CHANGES, notice(6)])
    assert strip_sizes(await store.read_recent_events("a", by_count(2))) == [notice(1), notice(6)]
    assert strip_page_sizes(await store.read_events_before("a", 7, by_count(2))) == LogPage(
        (notice(1), notice(6))
    )
    assert await store.read_events_after("a", 1) == [*STATE_CHANGES, notice(6)]


async def test_hidden_events_stay_logged_for_reading_after_a_seq(subject: Subject) -> None:
    store = subject.store
    await store.append("a", [notice(1), reasoning(2)])
    assert await store.read_events_after("a", 0) == [notice(1), reasoning(2)]


async def read_role(store: SessionStore, role: str) -> PagedRole:
    return await store.read_role("a", role)


PLANNERS = [started(1, PLANNER_AGENT, "planner"), said(2, PLANNER_AGENT), thought(3, PLANNER_AGENT)]


async def logged_with_a_busy_coder(store: SessionStore) -> int:
    """Log the planner's events, then 600 of a coder's after a message to the planner, in the
    session ``a``, and the planner's in another session; returns the last ``seq`` logged."""
    coders = [said(seq, CODER_AGENT) for seq in range(7, 607)]
    await store.append(
        "b", [started(4, PLANNER_AGENT, "planner", "b"), said(5, PLANNER_AGENT, "b")]
    )
    await store.append(
        "a", [*PLANNERS, sent_to(6, "planner"), started(607, CODER_AGENT, "coder"), *coders[:-1]]
    )
    await store.append("a", [said(608, PLANNER_AGENT), coders[-1]])
    return 608


async def test_a_roles_page_holds_only_its_shown_events_in_the_session(
    subject: Subject,
) -> None:
    store = subject.store
    last = await logged_with_a_busy_coder(store)
    assert strip_page_sizes(
        await store.read_events_before(
            "a", last + 1, by_count(200), role=await read_role(store, "planner")
        )
    ) == LogPage((PLANNERS[0], PLANNERS[1], sent_to(6, "planner"), said(608, PLANNER_AGENT)))


async def test_a_roles_page_counts_only_its_events_against_its_limit(subject: Subject) -> None:
    store = subject.store
    last = await logged_with_a_busy_coder(store)
    assert strip_page_sizes(
        await store.read_events_before(
            "a", last + 1, by_count(2), role=await read_role(store, "planner")
        )
    ) == LogPage((sent_to(6, "planner"), said(608, PLANNER_AGENT)), 6)
    assert strip_page_sizes(
        await store.read_events_before("a", 6, by_count(2), role=await read_role(store, "planner"))
    ) == LogPage((PLANNERS[0], PLANNERS[1]))


async def test_a_roles_page_holds_the_events_naming_it_and_none_naming_another(
    subject: Subject,
) -> None:
    store = subject.store
    named = [
        reset(1, "planner"),
        reset(2, "experimenter"),
        asked(3, "planner"),
        asked(4, "experimenter"),
        answered(5, "planner"),
        answered(6, "experimenter"),
        approval_asked(7, "planner"),
        approval_asked(8, "experimenter"),
    ]
    await store.append("a", named)
    assert strip_page_sizes(
        await store.read_events_before(
            "a", len(named) + 1, by_count(200), role=await read_role(store, "planner")
        )
    ) == LogPage(tuple(named[::2]))


async def logged_far_behind_a_busy_coder(store: SessionStore) -> int:
    """Log the planner's events, then more of a coder's than a role's page reads, in the
    session ``a``; returns the last ``seq`` logged."""
    coders = [said(seq, CODER_AGENT) for seq in range(5, ROLE_SCAN_ROWS + 505)]
    await store.append("a", [*PLANNERS, started(4, CODER_AGENT, "coder"), *coders])
    return coders[-1].seq


async def follow_pages(store: SessionStore, page: LogPage, role: PagedRole) -> list[LogPage]:
    if page.resume_seq is None:
        return []
    following = strip_page_sizes(
        await store.read_events_before("a", page.resume_seq, by_count(200), role)
    )
    return [following, *await follow_pages(store, following, role)]


async def test_a_roles_page_stops_short_of_its_events_far_behind_and_resumes_towards_them(
    subject: Subject,
) -> None:
    store = subject.store
    last = await logged_far_behind_a_busy_coder(store)
    role = await read_role(store, "planner")
    first = strip_page_sizes(await store.read_events_before("a", last + 1, by_count(200), role))
    pages = await follow_pages(store, first, role)
    assert first == LogPage((), last + 1 - ROLE_SCAN_ROWS)
    assert [event for page in pages for event in page.events] == [PLANNERS[0], PLANNERS[1]]
    assert not pages[-1].more


async def test_a_role_never_in_the_log_has_one_empty_page_with_none_remaining(
    subject: Subject,
) -> None:
    store = subject.store
    last = await logged_far_behind_a_busy_coder(store)
    role = await read_role(store, "experimenter")
    assert strip_page_sizes(
        await store.read_events_before("a", last + 1, by_count(200), role)
    ) == LogPage(())


async def logged_deep_behind_a_busy_coder(store: SessionStore) -> int:
    """Log more of a coder's events than a role's page reads, then the planner's, then more of
    the coder's again, in the session ``a``; returns the last ``seq`` logged."""
    early = [said(seq, CODER_AGENT) for seq in range(2, ROLE_SCAN_ROWS + 1001)]
    planners = [started(3001, PLANNER_AGENT, "planner"), said(3002, PLANNER_AGENT)]
    late = [said(seq, CODER_AGENT) for seq in range(3003, ROLE_SCAN_ROWS + 3503)]
    await store.append("a", [started(1, CODER_AGENT, "coder"), *early, *planners, *late])
    return late[-1].seq


async def test_a_roles_paging_stops_at_its_first_event_deep_in_the_log(subject: Subject) -> None:
    store = subject.store
    last = await logged_deep_behind_a_busy_coder(store)
    role = await read_role(store, "planner")
    first = strip_page_sizes(await store.read_events_before("a", last + 1, by_count(200), role))
    assert first == LogPage((), last + 1 - ROLE_SCAN_ROWS)
    assert await follow_pages(store, first, role) == [
        LogPage((started(3001, PLANNER_AGENT, "planner"), said(3002, PLANNER_AGENT)))
    ]


async def test_a_role_has_no_events_before_its_first(subject: Subject) -> None:
    store = subject.store
    await logged_deep_behind_a_busy_coder(store)
    role = await read_role(store, "planner")
    assert strip_page_sizes(
        await store.read_events_before("a", 3001, by_count(200), role)
    ) == LogPage(())


async def test_a_roles_agents_are_those_its_session_started_in_it(subject: Subject) -> None:
    store = subject.store
    await logged_with_a_busy_coder(store)
    assert (await read_role(store, "planner")).agent_ids == {PLANNER_AGENT}
    assert (await read_role(store, "experimenter")).agent_ids == frozenset()


async def test_a_roles_first_event_is_its_oldest_naming_it_in_the_session(
    subject: Subject,
) -> None:
    store = subject.store
    await logged_with_a_busy_coder(store)
    await store.append("a", [reset(609, "experimenter"), said(610, CODER_AGENT)])
    assert (await read_role(store, "planner")).first_seq == 1
    assert (await read_role(store, "experimenter")).first_seq == 609
    assert (await read_role(store, "reviewer")).first_seq is None


def _mixed(seq: int) -> EventEnvelope:
    return notice(seq) if seq % 2 else reasoning(seq)


async def test_events_after_a_seq_that_cant_be_read_raise(subject: Subject) -> None:
    await subject.store.append("a", [notice(1)])
    await subject.break_down()
    with pytest.raises(ReadFailed):
        await subject.store.read_events_after("a", 0)


async def test_saved_last_fired_times_replace_those_saved_before(subject: Subject) -> None:
    store = subject.store
    assert await store.load_fired_times() == {}
    await store.save_fired_times({"nightly": WHEN, "weekly": WHEN})
    await store.save_fired_times({"nightly": WHEN})
    assert await store.load_fired_times() == {"nightly": WHEN}


async def test_bounds_that_cant_be_read_raise(subject: Subject) -> None:
    await subject.store.append("a", [notice(1)])
    await subject.break_down()
    with pytest.raises(ReadFailed):
        await subject.store.read_log_bounds("a", 1)


async def page_back(
    store: SessionStore, before_seq: int, limit: PageLimit, role: PagedRole | None = None
) -> list[LogPage]:
    page = strip_page_sizes(await store.read_events_before("a", before_seq, limit, role))
    if page.resume_seq is None:
        return [page]
    return [page, *await page_back(store, page.resume_seq, limit, role)]


def two_of(envelope: EventEnvelope) -> PageLimit:
    return PageLimit(10, 2 * measure_event(envelope) + 1)


async def test_a_page_cut_by_size_has_more_from_its_oldest_event(subject: Subject) -> None:
    store = subject.store
    await store.append("a", [notice(seq) for seq in range(1, 10)])
    assert strip_page_sizes(await store.read_events_before("a", 10, two_of(notice(9)))) == LogPage(
        (notice(8), notice(9)), 8
    )


async def test_pages_cut_by_size_hold_every_event_once(subject: Subject) -> None:
    store = subject.store
    await store.append("a", [notice(seq) for seq in range(1, 10)])
    pages = await page_back(store, 10, two_of(notice(9)))
    assert [event for page in reversed(pages) for event in page.events] == [
        notice(seq) for seq in range(1, 10)
    ]
    assert [len(page.events) for page in pages] == [2, 2, 2, 2, 1]


async def test_a_roles_pages_cut_by_size_hold_each_of_its_events_once(subject: Subject) -> None:
    store = subject.store
    planners = [
        started(1, PLANNER_AGENT, "planner"),
        *(said(s, PLANNER_AGENT) for s in (3, 5, 7, 9)),
    ]
    coders = [started(2, CODER_AGENT, "coder"), *(said(s, CODER_AGENT) for s in (4, 6, 8))]
    await store.append("a", sorted([*planners, *coders], key=lambda envelope: envelope.seq))
    pages = await page_back(
        store, 10, two_of(said(9, PLANNER_AGENT)), await read_role(store, "planner")
    )
    assert pages[0] == LogPage((planners[3], planners[4]), 7)
    assert [event for page in reversed(pages) for event in page.events] == planners


async def test_the_recent_events_cut_by_size_are_the_newest_within_it(subject: Subject) -> None:
    store = subject.store
    await store.append("a", [notice(seq) for seq in range(1, 10)])
    assert strip_sizes(await store.read_recent_events("a", two_of(notice(9)))) == [
        notice(8),
        notice(9),
    ]


async def test_an_event_larger_than_the_size_comes_alone_on_its_page(subject: Subject) -> None:
    store = subject.store
    await store.append("a", [notice(1), notice(2), notice(3, message="x" * 500)])
    assert strip_page_sizes(await store.read_events_before("a", 4, PageLimit(10, 100))) == LogPage(
        (notice(3, message="x" * 500),), 3
    )
    assert strip_sizes(await store.read_recent_events("a", PageLimit(10, 100))) == [
        notice(3, message="x" * 500)
    ]
