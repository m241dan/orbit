import sqlite3

import pytest

from orbit.agent.domain.replay import LogBounds, LogPage, PageLimit, SizedEvent, measure_event
from orbit.agent.external import sqlite_log
from orbit.agent.external.sqlite_log import PageAsked
from orbit.agent.external.sqlite_schema import transaction
from orbit.protocol import EventEnvelope, encode
from tests.agent_fakes import by_count, notice, strip_page_sizes, strip_sizes
from tests.role_events import CODER_AGENT, PLANNER_AGENT, said, started

WORKSPACE = "w1"


def size_of(connection: sqlite3.Connection, session_id: str = "a") -> int | None:
    row = connection.execute(
        "SELECT size FROM logs WHERE workspace_id = ? AND session_id = ?", (WORKSPACE, session_id)
    ).fetchone()
    return None if row is None else int(row[0])


def length(envelope: EventEnvelope) -> int:
    return len(encode(envelope).encode())


def test_append_skips_seqs_the_log_holds_and_counts_only_those_added_in_its_size(
    connection: sqlite3.Connection,
) -> None:
    first = [notice(1), notice(2)]
    assert sqlite_log.append(connection, WORKSPACE, "a", first) == (2, 2)
    again = [notice(2, message="again"), notice(3)]
    assert sqlite_log.append(connection, WORKSPACE, "a", again) == (1, 3)
    assert size_of(connection) == sum(map(length, [notice(1), notice(2), notice(3)]))
    assert strip_sizes(sqlite_log.read_recent_events(connection, WORKSPACE, "a", by_count(10))) == [
        notice(1),
        notice(2),
        notice(3),
    ]


def test_append_of_nothing_adds_none_and_raises_no_seq(connection: sqlite3.Connection) -> None:
    assert sqlite_log.append(connection, WORKSPACE, "a", []) == (0, 0)
    assert size_of(connection) == 0
    assert sqlite_log.max_seq(connection) == 0


def test_max_seq_counts_seqs_reserved_and_appended(connection: sqlite3.Connection) -> None:
    sqlite_log.append(connection, WORKSPACE, "a", [notice(4)])
    sqlite_log.reserve(connection, 9)
    sqlite_log.reserve(connection, 7)
    assert sqlite_log.max_seq(connection) == 9


def test_before_and_after_read_around_a_seq(connection: sqlite3.Connection) -> None:
    sqlite_log.append(connection, WORKSPACE, "a", [notice(seq) for seq in range(1, 6)])
    assert strip_page_sizes(
        sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(4, by_count(2)))
    ) == LogPage((notice(2), notice(3)), 2)
    assert strip_page_sizes(
        sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(3, by_count(2)))
    ) == LogPage((notice(1), notice(2)))
    assert sqlite_log.read_events_after(connection, WORKSPACE, "a", 3) == [notice(4), notice(5)]


def test_an_events_logged_size_is_its_measure(connection: sqlite3.Connection) -> None:
    sqlite_log.append(connection, WORKSPACE, "a", [notice(1)])
    row = connection.execute("SELECT size FROM events WHERE seq = 1").fetchone()
    assert row[0] == measure_event(notice(1))


def test_events_read_come_with_the_size_logged_for_them(connection: sqlite3.Connection) -> None:
    sqlite_log.append(connection, WORKSPACE, "a", [notice(1), notice(2)])
    connection.execute("UPDATE events SET size = 7 WHERE seq = 1")
    sized = [SizedEvent(notice(1), 7), SizedEvent(notice(2), length(notice(2)))]
    assert sqlite_log.read_recent_events(connection, WORKSPACE, "a", by_count(10)) == sized
    page = sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(3, by_count(10)))
    assert page == LogPage(tuple(sized))


INVALID_NOTICE = '{"seq": 2, "session": "a", "payload": {"type": "notice"}}'


def test_a_row_that_isnt_json_fails_each_read_naming_its_seq(
    connection: sqlite3.Connection,
) -> None:
    sqlite_log.append(connection, WORKSPACE, "a", [notice(1), notice(2), notice(3)])
    connection.execute("UPDATE events SET json = '{oops' WHERE seq = 2")
    match = r"^event 2 isn't a valid envelope: Not JSON: "
    with pytest.raises(sqlite_log.UndecodableEvent, match=match):
        strip_sizes(sqlite_log.read_recent_events(connection, WORKSPACE, "a", by_count(10)))
    with pytest.raises(sqlite_log.UndecodableEvent, match=match):
        strip_page_sizes(
            sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(3, by_count(10)))
        )
    with pytest.raises(sqlite_log.UndecodableEvent, match=match):
        sqlite_log.read_events_after(connection, WORKSPACE, "a", 1)


def test_a_known_event_with_an_invalid_payload_fails_the_read_but_an_unknown_type_is_skipped(
    connection: sqlite3.Connection,
) -> None:
    sqlite_log.append(connection, WORKSPACE, "a", [notice(1), notice(2), notice(3)])
    connection.execute(
        "UPDATE events SET json = replace(json, '\"notice\"', '\"later\"') WHERE seq = 1"
    )
    assert strip_sizes(sqlite_log.read_recent_events(connection, WORKSPACE, "a", by_count(10))) == [
        notice(2),
        notice(3),
    ]
    connection.execute("UPDATE events SET json = ? WHERE seq = 2", (INVALID_NOTICE,))
    with pytest.raises(sqlite_log.UndecodableEvent, match=r"^event 2 isn't a valid envelope: "):
        strip_sizes(sqlite_log.read_recent_events(connection, WORKSPACE, "a", by_count(10)))
    assert sqlite_log.read_events_after(connection, WORKSPACE, "a", 2) == [notice(3)]


def test_trim_keeps_the_newest_event_alone_when_it_is_over_the_target(
    connection: sqlite3.Connection,
) -> None:
    newest = notice(3, message="x" * 1_000)
    sqlite_log.append(connection, WORKSPACE, "a", [notice(1), notice(2), newest])
    sqlite_log.trim(connection, WORKSPACE, "a", 500, 100)
    assert strip_sizes(sqlite_log.read_recent_events(connection, WORKSPACE, "a", by_count(10))) == [
        newest
    ]
    assert size_of(connection) == length(newest)
    assert sqlite_log.is_trimmed(connection, WORKSPACE, "a")


def test_trim_leaves_a_log_within_its_limit(connection: sqlite3.Connection) -> None:
    sqlite_log.append(connection, WORKSPACE, "a", [notice(1), notice(2)])
    sqlite_log.trim(connection, WORKSPACE, "a", 10_000, 1)
    assert strip_sizes(sqlite_log.read_recent_events(connection, WORKSPACE, "a", by_count(10))) == [
        notice(1),
        notice(2),
    ]
    assert not sqlite_log.is_trimmed(connection, WORKSPACE, "a")


def test_bounds_count_forgotten_seqs_as_others_and_trimmed_seqs_as_its_own(
    connection: sqlite3.Connection,
) -> None:
    sqlite_log.append(connection, WORKSPACE, "b", [notice(5, "b")])
    sqlite_log.append(connection, WORKSPACE, "a", [notice(6), notice(7, message="x" * 1_000)])
    sqlite_log.append(connection, WORKSPACE, "c", [notice(3, "c")])
    with transaction(connection):
        sqlite_log.forget_log(connection, WORKSPACE, "b")
    sqlite_log.trim(connection, WORKSPACE, "a", 100, 100)
    bounds = sqlite_log.read_log_bounds(connection, WORKSPACE, "a", 6)
    assert bounds == LogBounds(first_seq=7, others_seq=5, own_seq=6)


def test_forget_log_deletes_the_sessions_events_and_its_size(
    connection: sqlite3.Connection,
) -> None:
    sqlite_log.append(connection, WORKSPACE, "a", [notice(1)])
    with transaction(connection):
        sqlite_log.forget_log(connection, WORKSPACE, "a")
    assert (
        strip_sizes(sqlite_log.read_recent_events(connection, WORKSPACE, "a", by_count(10))) == []
    )
    assert size_of(connection) is None
    assert sqlite_log.read_log_bounds(connection, WORKSPACE, "a", 1).others_seq == 1


CHECKS_PROPOSED = (
    '{"seq": 2, "session": "a", "payload": {"type": "checks_proposed", "agent_id": "agent-1",'
    ' "task_id": "1", "steps": [{"name": "Tests", "command": ["pytest"], "set": null}],'
    ' "setup": null, "sets": {}, "triggers": {}, "reports": {}}}'
)
PROPOSAL_DECIDED = (
    '{"seq": 3, "session": "a", "payload": {"type": "proposal_decided", "command_id": "c1",'
    ' "agent_id": "agent-1", "task_id": "1", "action": "accept", "feedback": ""}}'
)


def test_logged_proposal_events_an_older_orbit_wrote_are_skipped_on_every_read(
    connection: sqlite3.Connection,
) -> None:
    sqlite_log.append(connection, WORKSPACE, "a", [notice(seq) for seq in range(1, 5)])
    connection.execute("UPDATE events SET json = ? WHERE seq = 2", (CHECKS_PROPOSED,))
    connection.execute("UPDATE events SET json = ? WHERE seq = 3", (PROPOSAL_DECIDED,))
    assert strip_sizes(sqlite_log.read_recent_events(connection, WORKSPACE, "a", by_count(10))) == [
        notice(1),
        notice(4),
    ]
    assert strip_page_sizes(
        sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(4, by_count(10)))
    ) == LogPage((notice(1),))
    assert sqlite_log.read_events_after(connection, WORKSPACE, "a", 1) == [notice(4)]


def traced(connection: sqlite3.Connection) -> list[str]:
    statements: list[str] = []
    connection.set_trace_callback(statements.append)
    return statements


def test_a_page_of_a_role_that_never_spoke_reads_no_events(
    connection: sqlite3.Connection,
) -> None:
    coders = [said(seq, CODER_AGENT) for seq in range(2, sqlite_log.ROLE_SCAN_ROWS + 100)]
    sqlite_log.append(connection, WORKSPACE, "a", [started(1, CODER_AGENT, "coder"), *coders])
    statements = traced(connection)
    role = sqlite_log.read_role(connection, WORKSPACE, "a", "experimenter")
    page = strip_page_sizes(
        sqlite_log.read_events_before(
            connection, WORKSPACE, "a", PageAsked(10_000, by_count(200), role)
        )
    )
    assert page == LogPage(())
    assert len(statements) == 2
    assert not any("ORDER BY seq" in statement for statement in statements)


def test_a_page_cut_by_size_resumes_where_it_ended(connection: sqlite3.Connection) -> None:
    sqlite_log.append(connection, WORKSPACE, "a", [notice(seq) for seq in range(1, 6)])
    limit = PageLimit(10, 2 * length(notice(5)))
    assert strip_page_sizes(
        sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(6, limit))
    ) == LogPage((notice(4), notice(5)), 4)
    assert strip_page_sizes(
        sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(4, limit))
    ) == LogPage((notice(2), notice(3)), 2)
    assert strip_page_sizes(
        sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(2, limit))
    ) == LogPage((notice(1),))


def test_a_roles_page_cut_by_size_resumes_from_its_oldest_event(
    connection: sqlite3.Connection,
) -> None:
    planners = [said(seq, PLANNER_AGENT) for seq in (2, 4, 6)]
    coders = [said(seq, CODER_AGENT) for seq in (3, 5)]
    started_planner = started(1, PLANNER_AGENT, "planner")
    logged = sorted([started_planner, *planners, *coders], key=lambda envelope: envelope.seq)
    sqlite_log.append(connection, WORKSPACE, "a", logged)
    role = sqlite_log.read_role(connection, WORKSPACE, "a", "planner")
    limit = PageLimit(10, 2 * length(planners[2]))
    assert strip_page_sizes(
        sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(7, limit, role))
    ) == LogPage((planners[1], planners[2]), 4)
    assert strip_page_sizes(
        sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(4, limit, role))
    ) == LogPage((planners[0],), 2)
    assert strip_page_sizes(
        sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(2, limit, role))
    ) == LogPage((started_planner,))


def test_the_recent_events_cut_by_size_are_the_newest_within_it(
    connection: sqlite3.Connection,
) -> None:
    sqlite_log.append(connection, WORKSPACE, "a", [notice(seq) for seq in range(1, 6)])
    limit = PageLimit(10, 2 * length(notice(5)) + 1)
    assert strip_sizes(sqlite_log.read_recent_events(connection, WORKSPACE, "a", limit)) == [
        notice(4),
        notice(5),
    ]


class RowCounter:
    def __init__(self) -> None:
        self.rows_read = 0

    def build_row(self, cursor: sqlite3.Cursor, row: tuple[object, ...]) -> tuple[object, ...]:
        self.rows_read += 1
        return row


def big_notice(seq: int) -> EventEnvelope:
    return notice(seq, message="x" * 100_000)


@pytest.fixture
def counter(connection: sqlite3.Connection) -> RowCounter:
    sqlite_log.append(connection, WORKSPACE, "a", [big_notice(seq) for seq in range(1, 11)])
    counting = RowCounter()
    connection.row_factory = counting.build_row
    return counting


def big_limit(kept: int) -> PageLimit:
    return PageLimit(100, kept * length(big_notice(10)))


def test_recent_events_read_no_row_past_the_first_over_the_size(
    connection: sqlite3.Connection, counter: RowCounter
) -> None:
    events = sqlite_log.read_recent_events(connection, WORKSPACE, "a", big_limit(2))
    assert strip_sizes(events) == [big_notice(9), big_notice(10)]
    assert counter.rows_read == 3


def test_a_page_before_a_seq_reads_no_row_past_the_first_over_the_size(
    connection: sqlite3.Connection, counter: RowCounter
) -> None:
    page = sqlite_log.read_events_before(connection, WORKSPACE, "a", PageAsked(10, big_limit(1)))
    assert strip_page_sizes(page) == LogPage((big_notice(9),), 9)
    assert counter.rows_read == 2
