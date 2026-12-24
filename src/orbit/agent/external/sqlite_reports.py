import sqlite3
from datetime import datetime

from orbit.agent.domain.reports import NewReport
from orbit.agent.external.sqlite_schema import transaction
from orbit.agent.external.sqlite_usage import stored_time
from orbit.protocol import ReportShown, ReportSummary


def save(connection: sqlite3.Connection, workspace: str, report: NewReport) -> int:
    """Add ``report`` to the workspace ``workspace``'s reports, numbered after the highest it ever
    gave, so a deleted report's id isn't given again; returns its id."""
    with transaction(connection):
        connection.execute(
            """INSERT INTO report_counters (workspace_id, last_id) VALUES (?, 1)
            ON CONFLICT (workspace_id) DO UPDATE SET last_id = last_id + 1""",
            (workspace,),
        )
        (last,) = connection.execute(
            "SELECT last_id FROM report_counters WHERE workspace_id = ?", (workspace,)
        ).fetchone()
        report_id = int(last)
        connection.execute(
            """INSERT INTO reports (workspace_id, id, title, body, author, session_id, at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                workspace,
                report_id,
                report.title,
                report.body,
                report.author,
                report.session_id,
                stored_time(report.at),
            ),
        )
    return report_id


def list_reports(connection: sqlite3.Connection, workspace: str) -> list[ReportSummary]:
    rows = connection.execute(
        "SELECT id, title, author, at FROM reports WHERE workspace_id = ? ORDER BY id DESC",
        (workspace,),
    ).fetchall()
    return [
        ReportSummary(id=report_id, title=title, author=author, time=datetime.fromisoformat(at))
        for report_id, title, author, at in rows
    ]


def load_report(
    connection: sqlite3.Connection, workspace: str, report_id: int
) -> ReportShown | None:
    row = connection.execute(
        "SELECT title, body, author, at FROM reports WHERE workspace_id = ? AND id = ?",
        (workspace, report_id),
    ).fetchone()
    if row is None:
        return None
    title, body, author, at = row
    when = datetime.fromisoformat(at)
    return ReportShown(id=report_id, title=title, body=body, author=author, time=when)


def delete(connection: sqlite3.Connection, workspace: str, report_id: int) -> bool:
    cursor = connection.execute(
        "DELETE FROM reports WHERE workspace_id = ? AND id = ?", (workspace, report_id)
    )
    return cursor.rowcount > 0
