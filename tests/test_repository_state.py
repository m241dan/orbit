from datetime import UTC, datetime, timedelta, timezone

import pytest

from orbit.agent.domain.merge_holds import FindingHold, Hold
from orbit.agent.domain.repository_state import (
    fired_json,
    knowledge_json,
    merge_holds_json,
    parse_fired,
    parse_knowledge,
    parse_merge_holds,
    parse_review_count,
    parse_sampled,
    sampled_json,
)
from orbit.agent.domain.reviews import KnowledgeCount, SuperReviewCount
from tests.session_builders import review_count_json


def test_merge_holds_round_trip_through_json() -> None:
    holds = (
        Hold("stress", "1a2b3c4", "Stress tests", "2 failed", 1),
        FindingHold("bugs-reviewer", "c1", "Fix the crash", "9", "batch-2", 2),
        Hold("soak", "c", "S", ""),
        FindingHold("security-reviewer", "c2", "Escape it", "12", None),
    )
    assert parse_merge_holds(merge_holds_json(holds)) == holds


def test_merge_holds_saved_before_findings_held_merges_read_as_set_holds() -> None:
    saved = '[{"name": "stress", "commit": "c1", "step": "Stress tests", "output": "", "fixes": 1}]'
    assert parse_merge_holds(saved) == (Hold("stress", "c1", "Stress tests", "", 1),)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{}",
        '[{"name": "stress"}]',
        '[{"fixes": -1}]',
        '[{"kind": "finding", "lens": "bugs-reviewer"}]',
        '[{"kind": "set", "name": "s", "commit": "c", "step": "S", "output": "", "fixes": -1}]',
        (
            '[{"kind": "finding", "lens": "l", "commit": "c", "title": "t", "task": "1",'
            ' "batch": null, "fixes": -1}]'
        ),
    ],
)
def test_unreadable_merge_holds_are_none(text: str) -> None:
    assert parse_merge_holds(text) == ()


def test_the_review_count_round_trips_through_json() -> None:
    assert parse_review_count(review_count_json(7)) == SuperReviewCount(7)


def test_the_review_count_and_last_super_commit_round_trip_through_json() -> None:
    assert parse_review_count(review_count_json(7, "abc")) == SuperReviewCount(7, "abc")


def test_the_review_count_and_its_sample_record_round_trip_through_json() -> None:
    text = '{"since_super": 1, "super_reviews": 3, "sampled": {"a.py": 1, "b.py": 3}}'
    assert parse_review_count(text) == SuperReviewCount(1, None, 3, {"a.py": 1, "b.py": 3})


def test_a_review_count_saved_before_the_sample_was_kept_has_no_super_reviews_or_record() -> None:
    assert parse_review_count(review_count_json(7, "abc")) == SuperReviewCount(7, "abc", 0, {})


def test_an_unreadable_review_count_is_zero() -> None:
    texts = (
        "",
        "{oops",
        "[]",
        '{"since_super": -1}',
        '{"since_super": "many"}',
        '{"since_super": 1, "last_super_commit": 5}',
        '{"since_super": 1, "super_reviews": -1}',
        '{"since_super": 1, "sampled": {"a.py": "often"}}',
        '{"since_super": 1, "sampled": {"a.py": -1}}',
    )
    assert [parse_review_count(text) for text in texts] == [SuperReviewCount()] * 9


def test_the_sample_record_round_trips_through_json() -> None:
    assert parse_sampled(sampled_json({"a.py": 1, "b.py": 3})) == {"a.py": 1, "b.py": 3}


def test_an_unreadable_sample_record_is_empty() -> None:
    texts = ("", "{oops", "[]", '{"a.py": "often"}', '{"a.py": -1}')
    assert [parse_sampled(text) for text in texts] == [{}] * 5


def test_the_knowledge_count_round_trips_through_json() -> None:
    count = KnowledgeCount({"knowledge-review": "abc"}, 2, {"docs/a.md": 1, "docs/b.md": 2})
    assert parse_knowledge(knowledge_json(count)) == count


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{oops",
        "[]",
        '{"reviews": -1}',
        '{"sampled": {"docs/a.md": "x"}}',
        '{"sampled": {"docs/a.md": -1}}',
        '{"commits": 3}',
    ],
)
def test_an_unreadable_knowledge_count_is_none_counted(text: str) -> None:
    assert parse_knowledge(text) == KnowledgeCount()


def test_a_knowledge_count_saved_empty_counts_none() -> None:
    assert parse_knowledge("{}") == KnowledgeCount()


def test_the_last_fired_times_round_trip_through_json() -> None:
    fired = {
        "nightly": datetime(2026, 11, 2, 3, 0, tzinfo=UTC),
        "weekly": datetime(2026, 11, 1, 9, 0, tzinfo=timezone(timedelta(hours=2))),
    }
    assert parse_fired(fired_json(fired)) == fired


def test_unreadable_last_fired_times_are_none() -> None:
    texts = ("", "{oops", "[]", '{"nightly": "soon"}', '{"nightly": "2026-11-02T03:00:00"}')
    assert [parse_fired(text) for text in texts] == [{}] * 5


TODAYS_KNOWLEDGE = '{"commits":{"knowledge-review":"abc"},"reviews":2,"sampled":{"docs/a.md":1}}'

TODAYS_HOLDS = (
    '[{"kind":"set","name":"stress","commit":"1a2b3c4","step":"Stress tests","output":"2 failed",'
    '"fixes":1},{"kind":"finding","lens":"bugs-reviewer","commit":"c1","title":"Fix the crash",'
    '"task":"9","batch":"batch-2","fixes":2},{"kind":"finding","lens":"security-reviewer",'
    '"commit":"c2","title":"Escape it","task":"12","batch":null,"fixes":1}]'
)

TODAYS_FIRED = '{"nightly":"2026-11-02T03:00:00Z","weekly":"2026-11-01T09:00:00+02:00"}'

TODAYS_REVIEW_COUNT = (
    '{"since_super":4,"last_super_commit":"abc","super_reviews":2,"sampled":{"a.py":1}}'
)


def test_todays_knowledge_reads_back_and_writes_the_same_json() -> None:
    count = KnowledgeCount({"knowledge-review": "abc"}, 2, {"docs/a.md": 1})
    assert parse_knowledge(TODAYS_KNOWLEDGE) == count
    assert knowledge_json(count) == TODAYS_KNOWLEDGE


def test_todays_merge_holds_read_back_and_write_the_same_json_with_their_kind() -> None:
    holds = (
        Hold("stress", "1a2b3c4", "Stress tests", "2 failed", 1),
        FindingHold("bugs-reviewer", "c1", "Fix the crash", "9", "batch-2", 2),
        FindingHold("security-reviewer", "c2", "Escape it", "12", None),
    )
    assert parse_merge_holds(TODAYS_HOLDS) == holds
    assert merge_holds_json(holds) == TODAYS_HOLDS


def test_todays_last_fired_times_read_back_and_write_the_same_json() -> None:
    fired = {
        "nightly": datetime(2026, 11, 2, 3, 0, tzinfo=UTC),
        "weekly": datetime(2026, 11, 1, 9, 0, tzinfo=timezone(timedelta(hours=2))),
    }
    assert parse_fired(TODAYS_FIRED) == fired
    assert fired_json(fired) == TODAYS_FIRED


def test_todays_review_count_reads_back() -> None:
    assert parse_review_count(TODAYS_REVIEW_COUNT) == SuperReviewCount(4, "abc", 2, {"a.py": 1})


def test_a_knowledge_count_with_an_unknown_key_is_none_counted() -> None:
    assert parse_knowledge('{"reviews": 2, "extra": 1}') == KnowledgeCount()


def test_merge_holds_of_an_unknown_kind_are_unreadable() -> None:
    saved = '[{"kind": "other", "name": "s", "commit": "c", "step": "S", "output": "", "fixes": 1}]'
    assert parse_merge_holds(saved) == ()
