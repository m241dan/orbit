from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.application.control_plane import ControlPlane
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.replay import (
    LogBounds,
    LogPage,
    PagedRole,
    PageLimit,
    SizedEvent,
    can_replay,
    encode_event,
    find_paged_role,
    find_role_agent_ids,
    in_order,
    join_page,
    join_paged_roles,
    keep_newest,
    measure_event,
    pending_bounds,
    select_role_events,
    take_newest,
)
from orbit.agent.domain.sessions import SessionRecord
from orbit.protocol import (
    PROTOCOL_VERSION,
    Catalog,
    CommandAccepted,
    CommandEnvelope,
    EventEnvelope,
    Hello,
    Notice,
    SessionStateChanged,
    Snapshot,
    Welcome,
    encode,
)
from orbit.wording import NO_STEPS_NOTE
from tests.agent_fakes import (
    ATTACH_ID,
    HELLO_ID,
    FakeStore,
    GatedLog,
    Ticks,
    attach_to,
    frontend,
    host_for,
    notice,
    publish,
    queued_envelopes,
    reasoning,
    served,
)
from tests.connection_helpers import taken
from tests.role_events import (
    CODER_AGENT,
    PLANNER_AGENT,
    answered,
    approval_asked,
    asked,
    called,
    finished,
    noticed,
    reset,
    said,
    sent_to,
    started,
    task_started,
)
from tests.session_builders import OPEN, store_logging
from tests.store_views import OwnView, database, open_view

WHEN = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("since", "bounds"),
    [
        (15, LogBounds(first_seq=10, others_seq=0, own_seq=15)),
        (20, LogBounds(first_seq=10, others_seq=0, own_seq=20)),
        (15, LogBounds(first_seq=10, others_seq=5, own_seq=12)),
        (15, LogBounds(first_seq=4, others_seq=13, own_seq=14)),
    ],
)
def test_a_frontend_catches_up_on_the_open_sessions_events_alone(
    since: int, bounds: LogBounds
) -> None:
    assert can_replay(since, 20, bounds)


@pytest.mark.parametrize(
    ("since", "bounds"),
    [
        pytest.param(
            15, LogBounds(first_seq=10, others_seq=18, own_seq=15), id="anothers_came_after_it"
        ),
        pytest.param(
            8, LogBounds(first_seq=10, others_seq=0, own_seq=7), id="older_than_whats_kept"
        ),
        pytest.param(
            21, LogBounds(first_seq=10, others_seq=0, own_seq=20), id="ahead_of_the_last_stamped"
        ),
        pytest.param(
            15, LogBounds(first_seq=None, others_seq=15, own_seq=None), id="it_saw_none_of_its_own"
        ),
        pytest.param(
            15, LogBounds(first_seq=16, others_seq=0, own_seq=None), id="its_first_came_after_it"
        ),
        pytest.param(
            15, LogBounds(first_seq=1, others_seq=15, own_seq=5), id="anothers_came_after_its_own"
        ),
    ],
)
def test_a_frontend_cant_catch_up_otherwise(since: int, bounds: LogBounds) -> None:
    assert not can_replay(since, 20, bounds)


BOUNDS = LogBounds(first_seq=10, others_seq=12, own_seq=14)


def test_nothing_pending_leaves_the_bounds_as_given() -> None:
    assert pending_bounds(BOUNDS, OPEN, 15, []) == BOUNDS


def test_the_sessions_own_pending_lower_its_first_seq_and_raise_its_own_up_to_since() -> None:
    pending = [(OPEN, notice(seq, OPEN)) for seq in (8, 15, 17)]

    assert pending_bounds(BOUNDS, OPEN, 15, pending) == LogBounds(
        first_seq=8, others_seq=12, own_seq=15
    )


def test_its_own_pending_after_since_leave_its_own_seq_as_logged() -> None:
    pending = [(OPEN, notice(seq, OPEN)) for seq in (16, 17)]
    assert pending_bounds(BOUNDS, OPEN, 15, pending) == BOUNDS


def test_another_sessions_pending_raise_others_seq() -> None:
    pending = [("other", notice(seq, "other")) for seq in (11, 16)]

    assert pending_bounds(BOUNDS, OPEN, 15, pending) == LogBounds(
        first_seq=10, others_seq=16, own_seq=14
    )


def test_a_session_with_nothing_logged_gets_its_first_seq_from_its_pending() -> None:
    empty = LogBounds(first_seq=None, others_seq=0, own_seq=None)
    pending = [(OPEN, notice(seq, OPEN)) for seq in (3, 4)]

    assert pending_bounds(empty, OPEN, 15, pending) == LogBounds(
        first_seq=3, others_seq=0, own_seq=4
    )


def test_envelopes_in_order_are_by_seq_each_once() -> None:
    assert in_order([notice(3, OPEN), notice(1, OPEN), notice(3, OPEN)]) == notices(1, 4)[::2]


def test_an_encoded_event_is_its_json_sized_in_utf8_bytes() -> None:
    envelope = notice(1, OPEN)
    encoded = encode_event(envelope)
    assert encoded.text == encode(envelope)
    assert encoded.size == len(encode(envelope).encode()) == measure_event(envelope)


def test_the_newest_kept_are_the_last_up_to_the_count() -> None:
    roomy = 10 * measure_event(notice(1, OPEN))
    assert keep_newest([], notices(1, 6), PageLimit(2, roomy)) == notices(4, 6)
    assert keep_newest([], notices(1, 3), PageLimit(5, roomy)) == notices(1, 3)


def test_the_newest_kept_stop_before_the_one_passing_the_size() -> None:
    size = measure_event(notice(1, OPEN))
    assert keep_newest([], notices(1, 4), PageLimit(10, size * 5 // 2)) == notices(2, 4)


def test_the_newest_kept_include_one_reaching_the_size_exactly() -> None:
    size = measure_event(notice(1, OPEN))
    assert keep_newest([], notices(1, 4), PageLimit(10, 2 * size)) == notices(2, 4)


def test_the_newest_event_is_kept_alone_when_larger_than_the_size() -> None:
    assert keep_newest([], notices(1, 4), PageLimit(10, 1)) == notices(3, 4)


def test_nothing_is_kept_of_no_events() -> None:
    assert keep_newest([], [], PageLimit(10, 100)) == []


def test_the_newest_kept_count_logged_events_by_their_logged_size() -> None:
    logged = [SizedEvent(notice(seq), 1) for seq in range(1, 4)]
    limit = PageLimit(10, measure_event(notice(4)) + 2)
    assert keep_newest(logged, [notice(4)], limit) == [notice(2), notice(3), notice(4)]


def test_the_newest_kept_count_an_event_logged_and_unwritten_once_by_its_logged_size() -> None:
    logged = [SizedEvent(notice(1), 1), SizedEvent(notice(2), 1)]
    assert keep_newest(logged, [notice(2)], PageLimit(10, 2)) == [notice(1), notice(2)]


def test_the_newest_kept_leave_out_events_frontends_dont_show() -> None:
    logged = [sized(reasoning(1)), sized(notice(2))]
    assert keep_newest(logged, [reasoning(3)], PageLimit(10, ROOMY)) == [notice(2)]


def test_taking_the_newest_stops_before_the_size_that_passes_the_budget() -> None:
    newest = take_newest([10, 10, 10], lambda size: size, PageLimit(10, 25))
    assert (newest.kept, newest.more) == ((10, 10), True)


def test_taking_the_newest_keeps_a_size_reaching_the_budget_exactly() -> None:
    newest = take_newest([10, 10], lambda size: size, PageLimit(10, 20))
    assert (newest.kept, newest.more) == ((10, 10), False)


def test_taking_the_newest_reads_no_further_than_the_first_it_refuses() -> None:
    sizes = iter([30, 10, 10])
    newest = take_newest(sizes, lambda size: size, PageLimit(10, 25))
    assert (newest.kept, newest.more, list(sizes)) == ((30,), True, [10])


def test_taking_the_newest_says_more_when_the_count_is_reached_before_the_end() -> None:
    newest = take_newest([1, 1, 1], lambda size: size, PageLimit(2, 100))
    assert (newest.kept, newest.more) == ((1, 1), True)


ROLES_STARTED = [started(1, PLANNER_AGENT, "planner"), started(2, CODER_AGENT, "coder")]


def test_a_roles_agents_are_those_started_in_it() -> None:
    assert find_role_agent_ids(ROLES_STARTED, "planner") == {PLANNER_AGENT}
    assert find_role_agent_ids(ROLES_STARTED, "experimenter") == frozenset()


def test_a_paged_roles_first_event_is_its_oldest_naming_it() -> None:
    envelopes = [
        sent_to(5, "planner"),
        said(2, CODER_AGENT),
        started(4, PLANNER_AGENT, "planner"),
        started(1, CODER_AGENT, "coder"),
    ]
    assert find_paged_role(envelopes, "planner") == PagedRole(
        "planner", frozenset({PLANNER_AGENT}), 4
    )
    assert find_paged_role(envelopes, "experimenter") == PagedRole(
        "experimenter", frozenset(), None
    )


@pytest.mark.parametrize(
    ("logged", "unwritten", "first_seq"),
    [(4, 9, 4), (9, 4, 4), (None, 9, 9), (4, None, 4), (None, None, None)],
)
def test_a_paged_role_joined_starts_at_the_older_first_event(
    logged: int | None, unwritten: int | None, first_seq: int | None
) -> None:
    joined = join_paged_roles(
        PagedRole("planner", frozenset({PLANNER_AGENT}), logged),
        PagedRole("planner", frozenset({"agent-3"}), unwritten),
    )
    assert joined == PagedRole("planner", frozenset({PLANNER_AGENT, "agent-3"}), first_seq)


@pytest.mark.parametrize(
    "envelope",
    [
        started(1, PLANNER_AGENT, "planner"),
        said(3, PLANNER_AGENT),
        called(4, PLANNER_AGENT),
        finished(5, PLANNER_AGENT),
        sent_to(6, "planner"),
        reset(7, "planner"),
        asked(8, "planner"),
        answered(9, "planner"),
        approval_asked(10, "planner"),
    ],
)
def test_a_roles_events_are_kept(envelope: EventEnvelope) -> None:
    assert select_role_events([envelope], "planner", frozenset({PLANNER_AGENT})) == [envelope]


@pytest.mark.parametrize(
    "envelope",
    [
        started(2, CODER_AGENT, "coder"),
        said(3, CODER_AGENT),
        called(4, CODER_AGENT),
        finished(5, CODER_AGENT),
        noticed(6),
        task_started(7),
        sent_to(8, "experimenter"),
        asked(9, "experimenter"),
        answered(10, "experimenter"),
        approval_asked(11, "experimenter"),
        reset(12, "experimenter"),
    ],
)
def test_other_events_are_dropped(envelope: EventEnvelope) -> None:
    assert select_role_events([envelope], "planner", frozenset({PLANNER_AGENT})) == []


def test_a_roles_events_keep_their_order() -> None:
    envelopes = [
        *ROLES_STARTED,
        said(3, CODER_AGENT),
        said(4, PLANNER_AGENT),
        sent_to(5, "planner"),
    ]
    agent_ids = find_role_agent_ids(envelopes, "planner")
    assert select_role_events(envelopes, "planner", agent_ids) == [
        envelopes[0],
        envelopes[3],
        envelopes[4],
    ]


ROOMY = 1024 * 1024


def notices(first: int, end: int) -> list[EventEnvelope]:
    return [notice(seq, OPEN) for seq in range(first, end)]


async def rejoin(session: WorkspaceHost, since: int | None, attach: str = OPEN) -> None:
    hello = Hello(client="orbit-tests", protocol_version=PROTOCOL_VERSION, since=since)
    await frontend(session).send(CommandEnvelope(command_id=HELLO_ID, payload=hello))
    attaching = attach_to(session, attach)
    await frontend(session).send(CommandEnvelope(command_id=ATTACH_ID, payload=attaching))


async def reconnected(
    store: FakeStore | None, since: int | None, attach: str = OPEN
) -> list[EventEnvelope]:
    session = host_for(store=store, clock=Ticks(), new_id=lambda: OPEN, workspace="/work")
    await rejoin(session, since, attach)
    await session.close()
    return queued_envelopes(session)


GREETING_NOTE = Notice(message=NO_STEPS_NOTE)


def kinds(sent: list[EventEnvelope]) -> list[type]:
    return [type(envelope.payload) for envelope in sent]


async def test_a_reconnecting_frontend_gets_what_it_missed_in_place_of_a_snapshot() -> None:
    store = store_logging(*(notice(seq, OPEN) for seq in range(10, 21)))
    sent = await reconnected(store, 15)

    assert kinds(sent[:2]) == [Welcome, Catalog]
    assert sent[2:7] == notices(16, 21)
    assert sent[7].payload == Notice(message="Workspace: /work")
    assert sent[8].payload == Notice(message=NO_STEPS_NOTE)
    assert sent[9].payload == CommandAccepted(command_id=ATTACH_ID)
    assert Snapshot not in kinds(sent)
    assert isinstance(sent[-1].payload, SessionStateChanged)
    assert store.appends == []


async def test_events_still_to_be_written_are_caught_up_on_once() -> None:
    store = GatedLog()
    session = host_for(store=store, clock=Ticks(), new_id=lambda: OPEN)
    await publish(session, Notice(message="a"))
    await store.waiting.wait()
    await publish(session, Notice(message="b"))
    await publish(session, Notice(message="c"))
    queued_envelopes(session)
    await rejoin(session, 1)
    store.gate.set()
    await session.close()

    replayed = [e for e in queued_envelopes(session) if isinstance(e.payload, Notice)]
    assert [(e.seq, e.payload) for e in replayed if e.payload != GREETING_NOTE] == [
        (2, Notice(message="b")),
        (3, Notice(message="c")),
    ]


@pytest.mark.parametrize(
    "logged",
    [
        [notice(seq, OPEN) for seq in range(10, 18)] + [notice(18, "other")],
        [notice(seq, OPEN) for seq in range(17, 21)],
        [notice(seq, "other") for seq in range(1, 16)],
        [notice(seq, OPEN) for seq in range(1, 6)] + [notice(seq, "other") for seq in range(6, 16)],
        [notice(seq, OPEN) for seq in range(16, 21)],
    ],
    ids=[
        "another session came after it",
        "older than what's kept",
        "the open session is new",
        "the open session's came before another's",
        "the open session's came after it",
    ],
)
async def test_a_frontend_that_cant_catch_up_gets_a_snapshot(logged: list[EventEnvelope]) -> None:
    sent = await reconnected(store_logging(*logged), 15)

    assert kinds(sent[:3]) == [Welcome, Catalog, Snapshot]
    assert not [envelope for envelope in sent if envelope.payload == Notice(message="n16")]


async def test_a_frontend_attaching_to_a_saved_session_gets_its_view_not_a_replay() -> None:
    store = store_logging(*(notice(seq, OPEN) for seq in range(10, 21)), notice(9, "earlier"))
    store.saved.append(SessionRecord(id="earlier", name="earlier", created=WHEN, last_active=WHEN))
    sent = await reconnected(store, 15, attach="earlier")

    [snapshot] = [e.payload for e in sent if isinstance(e.payload, Snapshot)]
    assert (snapshot.session.id, snapshot.active) == ("earlier", False)
    assert not [envelope for envelope in sent if envelope.payload == Notice(message="n16")]


async def test_a_hello_gets_nothing_it_missed_until_it_attaches() -> None:
    store = store_logging(*(notice(seq, OPEN) for seq in range(10, 21)))
    session = host_for(store=store, clock=Ticks(), new_id=lambda: OPEN)
    hello = Hello(client="orbit-tests", protocol_version=PROTOCOL_VERSION, since=15)
    await frontend(session).send(CommandEnvelope(command_id=HELLO_ID, payload=hello))
    await session.close()

    assert kinds(queued_envelopes(session)) == [Welcome, Catalog]


async def test_a_frontend_ahead_of_the_log_gets_a_snapshot() -> None:
    sent = await reconnected(store_logging(*(notice(seq, OPEN) for seq in range(10, 21))), 21)
    assert kinds(sent[:3]) == [Welcome, Catalog, Snapshot]


async def test_a_frontend_with_no_store_to_catch_up_from_gets_a_snapshot() -> None:
    sent = await reconnected(None, 0)
    assert kinds(sent[:3]) == [Welcome, Catalog, Snapshot]


async def test_a_frontend_that_gave_no_seq_gets_a_snapshot() -> None:
    sent = await reconnected(store_logging(*(notice(seq, OPEN) for seq in range(10, 21))), None)
    assert kinds(sent[:3]) == [Welcome, Catalog, Snapshot]


async def test_a_frontend_whose_missed_events_cant_be_read_gets_a_snapshot() -> None:
    store = FakeStore()
    store.after_failure = "database is locked"
    store.logged = [notice(1, OPEN)]
    sent = await reconnected(store, 1)
    assert kinds(sent[:3]) == [Welcome, Catalog, Snapshot]


async def greeted(
    plane: ControlPlane, host: WorkspaceHost, since: int | None
) -> list[EventEnvelope]:
    connection = plane.connect()
    hello = Hello(client="orbit-tests", protocol_version=PROTOCOL_VERSION, since=since)
    await connection.send(CommandEnvelope(command_id=HELLO_ID, payload=hello))
    if since is not None:
        attach = CommandEnvelope(command_id=ATTACH_ID, payload=attach_to(host))
        await connection.send(attach)
    return taken(connection)


def highest_logged(state: Path) -> int:
    with database(state) as connection:
        (seq,) = connection.execute(
            """SELECT max(coalesce((SELECT max(seq) FROM events), 0),
                (SELECT max(forgotten_seq) FROM workspaces))"""
        ).fetchone()
        return int(seq)


async def ran_unlogged(state: Path, workspace: Path) -> int:
    store = await open_view(state, workspace)
    first = host_for(store=store, clock=Ticks(), new_id=lambda: "session-1")
    await publish(first, Notice(message="logged"))
    plane = served(first)
    seqs = [envelope.seq for _ in range(3) for envelope in await greeted(plane, first, None)]
    await plane.close()
    await store.close()
    assert highest_logged(state) < max(seqs)
    return max(seqs)


async def restarted(state: Path, workspace: Path) -> tuple[OwnView, WorkspaceHost, ControlPlane]:
    store = await open_view(state, workspace)
    host = host_for(store=store, clock=Ticks(), new_id=lambda: "session-2")
    return store, host, served(host)


async def test_a_restarted_orbit_stamps_past_every_seq_handed_out_though_never_logged(
    tmp_path: Path, workspace: Path
) -> None:
    handed_out = await ran_unlogged(tmp_path / "state", workspace)
    store, host, plane = await restarted(tmp_path / "state", workspace)
    sent = await greeted(plane, host, None)
    await plane.close()
    await store.close()

    assert min(envelope.seq for envelope in sent) > handed_out


async def test_a_frontend_that_saw_unlogged_events_before_a_restart_gets_a_snapshot(
    tmp_path: Path, workspace: Path
) -> None:
    since = await ran_unlogged(tmp_path / "state", workspace)
    store, host, plane = await restarted(tmp_path / "state", workspace)
    for seq in range(20):
        await publish(host, Notice(message=f"n{seq}"))
    sent = await greeted(plane, host, since)
    await plane.close()
    await store.close()

    assert kinds(sent[:3]) == [Welcome, Catalog, Snapshot]


def test_a_page_joins_the_unwritten_events_before_its_seq_and_from_where_it_resumes() -> None:
    page = LogPage((sized(notice(5)), sized(notice(6))), 5)
    unwritten = [notice(3), reasoning(7), notice(8), notice(9)]
    assert join_page(page, unwritten, 9, PageLimit(10, ROOMY)) == LogPage(
        (notice(5), notice(6), notice(8)), 5
    )


def test_a_joined_page_past_its_limit_resumes_from_its_oldest_event() -> None:
    page = LogPage((sized(notice(1)), sized(notice(2))))
    assert join_page(page, [notice(3)], 10, PageLimit(2, ROOMY)) == LogPage(
        (notice(2), notice(3)), 2
    )


def test_a_joined_page_past_its_size_resumes_from_its_oldest_event() -> None:
    page = LogPage((sized(notice(1)), sized(notice(2))))
    size = 2 * measure_event(notice(3))
    assert join_page(page, [notice(3)], 10, PageLimit(10, size)) == LogPage(
        (notice(2), notice(3)), 2
    )


def test_a_joined_page_counts_its_logged_events_by_their_logged_size() -> None:
    page = LogPage((SizedEvent(notice(1), 1), SizedEvent(notice(2), 1)))
    limit = PageLimit(10, measure_event(notice(3)) + 1)
    assert join_page(page, [notice(3)], 10, limit) == LogPage((notice(2), notice(3)), 2)


def test_a_joined_page_within_its_limit_keeps_the_logged_pages_resume() -> None:
    page = LogPage((sized(notice(5)),), 5)
    assert join_page(page, [notice(6)], 10, PageLimit(10, ROOMY)) == LogPage(
        (notice(5), notice(6)), 5
    )


def sized(envelope: EventEnvelope) -> SizedEvent:
    return SizedEvent(envelope, measure_event(envelope))
