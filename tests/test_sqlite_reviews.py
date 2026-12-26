import sqlite3
from datetime import UTC, datetime

from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.reviews import KnowledgeCount, SuperReviewCount
from orbit.agent.external import sqlite_reviews

WORKSPACE = "w1"
WHEN = datetime(2026, 12, 24, 9, 30, tzinfo=UTC)
HOLD = Hold("stress", "1a2b3c4", "Stress tests", "2 failed", 1)


def test_an_unsaved_reviews_row_reads_as_empty(connection: sqlite3.Connection) -> None:
    assert sqlite_reviews.read_review_count(connection, WORKSPACE) == SuperReviewCount()
    assert sqlite_reviews.read_merge_holds(connection, WORKSPACE) == ()
    assert sqlite_reviews.read_fired_times(connection, WORKSPACE) == {}
    assert sqlite_reviews.read_record_moves(connection, WORKSPACE) == {}


def test_the_review_count_round_trips(connection: sqlite3.Connection) -> None:
    count = SuperReviewCount(2, "abc", 3, {"a.py": 1}, KnowledgeCount({"k": "def"}, 2, {}))
    sqlite_reviews.save_review_count(connection, WORKSPACE, count)
    assert sqlite_reviews.read_review_count(connection, WORKSPACE) == count


def test_the_commits_of_the_knowledge_reviews_and_the_reviews_of_their_own_round_trip(
    connection: sqlite3.Connection,
) -> None:
    count = SuperReviewCount(knowledge=KnowledgeCount({"knowledge-review": "a1", "lessons": "b2"}))
    sqlite_reviews.save_review_count(connection, WORKSPACE, count)
    assert sqlite_reviews.read_review_count(connection, WORKSPACE) == count


def test_merge_holds_round_trip(connection: sqlite3.Connection) -> None:
    sqlite_reviews.save_merge_holds(connection, WORKSPACE, (HOLD,))
    assert sqlite_reviews.read_merge_holds(connection, WORKSPACE) == (HOLD,)


def test_fired_times_round_trip(connection: sqlite3.Connection) -> None:
    sqlite_reviews.save_fired_times(connection, WORKSPACE, {"nightly": WHEN})
    assert sqlite_reviews.read_fired_times(connection, WORKSPACE) == {"nightly": WHEN}


def test_record_moves_round_trip_and_a_later_move_replaces_the_earlier(
    connection: sqlite3.Connection,
) -> None:
    sqlite_reviews.save_record_moves(connection, WORKSPACE, {"a.md": "b.md"})
    sqlite_reviews.save_record_moves(connection, WORKSPACE, {"a.md": "c.md", "d.md": "e.md"})
    moves = sqlite_reviews.read_record_moves(connection, WORKSPACE)
    assert moves == {"a.md": "c.md", "d.md": "e.md"}


def test_each_field_of_the_reviews_row_keeps_the_others(connection: sqlite3.Connection) -> None:
    sqlite_reviews.save_review_count(connection, WORKSPACE, SuperReviewCount(4))
    sqlite_reviews.save_merge_holds(connection, WORKSPACE, (HOLD,))
    sqlite_reviews.save_fired_times(connection, WORKSPACE, {"nightly": WHEN})
    assert sqlite_reviews.read_review_count(connection, WORKSPACE) == SuperReviewCount(4)
    assert sqlite_reviews.read_merge_holds(connection, WORKSPACE) == (HOLD,)
    assert sqlite_reviews.read_fired_times(connection, WORKSPACE) == {"nightly": WHEN}
