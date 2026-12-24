import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime

from orbit.agent.domain.merge_holds import AnyHold
from orbit.agent.domain.repository_state import (
    fired_json,
    knowledge_json,
    merge_holds_json,
    parse_fired,
    parse_knowledge,
    parse_merge_holds,
    parse_sampled,
    sampled_json,
)
from orbit.agent.domain.reviews import SuperReviewCount

_REVIEW_COLUMNS = "since_super, last_super_commit, super_reviews, sampled, knowledge"


def read_review_count(connection: sqlite3.Connection, workspace: str) -> SuperReviewCount:
    row = connection.execute(
        f"SELECT {_REVIEW_COLUMNS} FROM reviews WHERE workspace_id = ?", (workspace,)
    ).fetchone()
    if row is None:
        return SuperReviewCount()
    since_super, last, super_reviews, sampled, knowledge = row
    last_commit = None if last is None else str(last)
    return SuperReviewCount(
        int(since_super),
        last_commit,
        int(super_reviews),
        parse_sampled(str(sampled)),
        parse_knowledge(str(knowledge)),
    )


def save_review_count(
    connection: sqlite3.Connection, workspace: str, count: SuperReviewCount
) -> None:
    connection.execute(
        f"""INSERT INTO reviews (workspace_id, {_REVIEW_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (workspace_id) DO UPDATE SET
        since_super = excluded.since_super, last_super_commit = excluded.last_super_commit,
        super_reviews = excluded.super_reviews, sampled = excluded.sampled,
        knowledge = excluded.knowledge""",
        (workspace, *_review_columns(count)),
    )


def read_merge_holds(connection: sqlite3.Connection, workspace: str) -> tuple[AnyHold, ...]:
    row = connection.execute(
        "SELECT merge_holds FROM reviews WHERE workspace_id = ?", (workspace,)
    ).fetchone()
    return () if row is None else parse_merge_holds(str(row[0]))


def save_merge_holds(
    connection: sqlite3.Connection, workspace: str, holds: Sequence[AnyHold]
) -> None:
    connection.execute(
        """INSERT INTO reviews (workspace_id, since_super, merge_holds) VALUES (?, 0, ?)
        ON CONFLICT (workspace_id) DO UPDATE SET merge_holds = excluded.merge_holds""",
        (workspace, merge_holds_json(holds)),
    )


def read_fired_times(connection: sqlite3.Connection, workspace: str) -> dict[str, datetime]:
    row = connection.execute(
        "SELECT fired FROM reviews WHERE workspace_id = ?", (workspace,)
    ).fetchone()
    return {} if row is None else parse_fired(str(row[0]))


def save_fired_times(
    connection: sqlite3.Connection, workspace: str, fired: Mapping[str, datetime]
) -> None:
    connection.execute(
        """INSERT INTO reviews (workspace_id, since_super, fired) VALUES (?, 0, ?)
        ON CONFLICT (workspace_id) DO UPDATE SET fired = excluded.fired""",
        (workspace, fired_json(fired)),
    )


def read_record_moves(connection: sqlite3.Connection, workspace: str) -> dict[str, str]:
    rows = connection.execute(
        "SELECT old_path, new_path FROM record_moves WHERE workspace_id = ?", (workspace,)
    ).fetchall()
    return {str(old): str(new) for old, new in rows}


def save_record_moves(
    connection: sqlite3.Connection, workspace: str, moves: Mapping[str, str]
) -> None:
    connection.executemany(
        """INSERT INTO record_moves (workspace_id, old_path, new_path) VALUES (?, ?, ?)
        ON CONFLICT (workspace_id, old_path) DO UPDATE SET new_path = excluded.new_path""",
        [(workspace, old, new) for old, new in moves.items()],
    )


def _review_columns(count: SuperReviewCount) -> tuple[int, str | None, int, str, str]:
    return (
        count.since_super,
        count.last_super_commit,
        count.super_reviews,
        sampled_json(count.sampled),
        knowledge_json(count.knowledge),
    )
