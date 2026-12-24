import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from orbit.agent.domain.usage_totals import (
    SpendFill,
    UsageRow,
    UsageTotalsData,
    find_unrecorded_spend,
    usage_totals,
)
from orbit.agent.external.sqlite_schema import transaction
from orbit.protocol import Usage

_SUMS = """sum(input_tokens), sum(output_tokens), sum(cache_creation_input_tokens),
    sum(cache_read_input_tokens), sum(cost_usd), sum(credits)"""

_LIFETIME = f"SELECT workspace_id, {_SUMS} FROM usage GROUP BY workspace_id"

_SESSION = f"""SELECT {_SUMS} FROM usage WHERE workspace_id = ? AND session_id = ?
    GROUP BY workspace_id, session_id"""


def stored_time(when: datetime) -> str:
    """``when`` as a row's ``at``: in UTC, to the microsecond, so rows sort by time as text."""
    return when.astimezone(UTC).isoformat(timespec="microseconds")


def record(connection: sqlite3.Connection, row: UsageRow) -> None:
    usage = row.usage
    connection.execute(
        """INSERT INTO usage (workspace_id, session_id, role, model, input_tokens, output_tokens,
            cache_creation_input_tokens, cache_read_input_tokens, cost_usd, credits, at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            row.workspace_id,
            row.session_id,
            row.role,
            row.model,
            usage.input_tokens,
            usage.output_tokens,
            usage.cache_creation_input_tokens,
            usage.cache_read_input_tokens,
            usage.cost_usd,
            usage.credits,
            stored_time(row.at),
        ),
    )


def _usage(sums: Sequence[Any]) -> Usage:
    inputs, outputs, cache_creation, cache_read, cost, credits = sums
    return Usage(
        input_tokens=int(inputs),
        output_tokens=int(outputs),
        cache_creation_input_tokens=int(cache_creation),
        cache_read_input_tokens=int(cache_read),
        cost_usd=float(cost),
        credits=float(credits),
    )


def _sum_session(connection: sqlite3.Connection, workspace_id: str, session_id: str) -> Usage:
    sums = connection.execute(_SESSION, (workspace_id, session_id)).fetchone()
    return Usage() if sums is None else _usage(sums)


def fill_spend(connection: sqlite3.Connection, fill: SpendFill) -> UsageRow | None:
    with transaction(connection):
        recorded = _sum_session(connection, fill.workspace_id, fill.session_id)
        unrecorded = find_unrecorded_spend(fill, recorded)
        if unrecorded is not None:
            record(connection, unrecorded)
    return unrecorded


def _today(connection: sqlite3.Connection, today_start: datetime) -> dict[str, Usage]:
    rows = connection.execute(
        f"SELECT workspace_id, {_SUMS} FROM usage WHERE at >= ? GROUP BY workspace_id",
        (stored_time(today_start),),
    )
    return {str(workspace): _usage(sums) for workspace, *sums in rows}


def _sum_lifetime(connection: sqlite3.Connection) -> dict[str, Usage]:
    rows = connection.execute(_LIFETIME)
    return {str(workspace): _usage(sums) for workspace, *sums in rows}


def read_usage_totals(connection: sqlite3.Connection, today_start: datetime) -> UsageTotalsData:
    return usage_totals(_today(connection, today_start), _sum_lifetime(connection))
