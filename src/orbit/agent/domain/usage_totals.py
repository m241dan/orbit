from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

from orbit.protocol import Usage, UsageTotal, UsageTotals, WorkspaceUsage

NO_ROLE = ""

EARLIER_AT = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class UsageRow:
    workspace_id: str
    session_id: str
    role: str
    model: str | None
    usage: Usage
    at: datetime


@dataclass(frozen=True)
class SpendTotals:
    today: Usage = field(default_factory=Usage)
    lifetime: Usage = field(default_factory=Usage)


@dataclass(frozen=True)
class UsageTotalsData:
    workspaces: Mapping[str, SpendTotals]
    total: SpendTotals


def keep_counted_fields(usage: Usage) -> Usage:
    return Usage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_creation_input_tokens=usage.cache_creation_input_tokens,
        cache_read_input_tokens=usage.cache_read_input_tokens,
        cost_usd=usage.cost_usd,
        credits=usage.credits,
    )


def subtract_usage(total: Usage, taken: Usage) -> Usage:
    total_fields, taken_fields = (
        keep_counted_fields(total).model_dump(),
        keep_counted_fields(taken).model_dump(),
    )
    return Usage(**{name: max(total_fields[name] - taken_fields[name], 0) for name in total_fields})


@dataclass(frozen=True)
class SpendFill:
    workspace_id: str
    session_id: str
    spent: Usage


def find_unrecorded_spend(fill: SpendFill, recorded: Usage) -> UsageRow | None:
    unrecorded = subtract_usage(fill.spent, recorded)
    if unrecorded == Usage():
        return None
    return UsageRow(fill.workspace_id, fill.session_id, NO_ROLE, None, unrecorded, EARLIER_AT)


def _summed(usages: Iterable[Usage]) -> Usage:
    return sum(usages, Usage())


def usage_totals(today: Mapping[str, Usage], lifetime: Mapping[str, Usage]) -> UsageTotalsData:
    workspaces = {
        workspace: SpendTotals(today.get(workspace, Usage()), lifetime.get(workspace, Usage()))
        for workspace in sorted({*today, *lifetime})
    }
    total = SpendTotals(
        _summed(totals.today for totals in workspaces.values()),
        _summed(totals.lifetime for totals in workspaces.values()),
    )
    return UsageTotalsData(workspaces, total)


def day_start(now: datetime) -> datetime:
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


@dataclass(frozen=True)
class DayTotals:
    day: datetime
    totals: UsageTotalsData


def roll_today_over(totals: DayTotals, day: datetime) -> DayTotals:
    if day == totals.day:
        return totals
    workspaces = {
        workspace: SpendTotals(Usage(), spend.lifetime)
        for workspace, spend in totals.totals.workspaces.items()
    }
    total = SpendTotals(Usage(), totals.totals.total.lifetime)
    return DayTotals(day, UsageTotalsData(workspaces, total))


def _add_spend(spend: SpendTotals, today: Usage, lifetime: Usage) -> SpendTotals:
    return SpendTotals(spend.today + today, spend.lifetime + lifetime)


def add_usage_row(totals: DayTotals, row: UsageRow) -> DayTotals:
    today = row.usage if row.at >= totals.day else Usage()
    workspaces = totals.totals.workspaces
    spend = _add_spend(workspaces.get(row.workspace_id, SpendTotals()), today, row.usage)
    added = dict(sorted({**workspaces, row.workspace_id: spend}.items()))
    total = _add_spend(totals.totals.total, today, row.usage)
    return DayTotals(totals.day, UsageTotalsData(added, total))


def _total(totals: SpendTotals) -> UsageTotal:
    return UsageTotal(today=totals.today, lifetime=totals.lifetime)


def totals_event(totals: UsageTotalsData) -> UsageTotals:
    workspaces = tuple(
        WorkspaceUsage(workspace=workspace, today=spend.today, lifetime=spend.lifetime)
        for workspace, spend in totals.workspaces.items()
    )
    return UsageTotals(workspaces=workspaces, total=_total(totals.total))
