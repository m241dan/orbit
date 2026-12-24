from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from orbit.protocol import Usage, UsageTotal, UsageTotals, WorkspaceUsage

SessionKey = tuple[str, str]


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


def subtract_usage(spent: Usage, recorded: Usage) -> Usage:
    mine, theirs = (
        keep_counted_fields(spent).model_dump(),
        keep_counted_fields(recorded).model_dump(),
    )
    return Usage(**{name: max(mine[name] - theirs[name], 0) for name in mine})


def _summed(usages: Iterable[Usage]) -> Usage:
    return sum(usages, Usage())


def usage_totals(
    today: Mapping[str, Usage],
    recorded: Mapping[SessionKey, Usage],
    spent: Mapping[SessionKey, Usage],
) -> UsageTotalsData:
    lifetime: dict[str, Usage] = {}
    for (workspace, _), usage in recorded.items():
        lifetime[workspace] = lifetime.get(workspace, Usage()) + usage
    for key, usage in spent.items():
        earlier = subtract_usage(usage, recorded.get(key, Usage()))
        lifetime[key[0]] = lifetime.get(key[0], Usage()) + earlier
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


def reset_today(known: DayTotals, day: datetime) -> DayTotals:
    if day == known.day:
        return known
    workspaces = {
        workspace: SpendTotals(Usage(), spend.lifetime)
        for workspace, spend in known.totals.workspaces.items()
    }
    total = SpendTotals(Usage(), known.totals.total.lifetime)
    return DayTotals(day, UsageTotalsData(workspaces, total))


def _add_spend(spend: SpendTotals, today: Usage, lifetime: Usage) -> SpendTotals:
    return SpendTotals(spend.today + today, spend.lifetime + lifetime)


def add_usage_row(known: DayTotals, row: UsageRow) -> DayTotals:
    today = row.usage if row.at >= known.day else Usage()
    workspaces = known.totals.workspaces
    spend = _add_spend(workspaces.get(row.workspace_id, SpendTotals()), today, row.usage)
    added = dict(sorted({**workspaces, row.workspace_id: spend}.items()))
    total = _add_spend(known.totals.total, today, row.usage)
    return DayTotals(known.day, UsageTotalsData(added, total))


def _total(totals: SpendTotals) -> UsageTotal:
    return UsageTotal(today=totals.today, lifetime=totals.lifetime)


def totals_event(totals: UsageTotalsData) -> UsageTotals:
    workspaces = tuple(
        WorkspaceUsage(workspace=workspace, today=spend.today, lifetime=spend.lifetime)
        for workspace, spend in totals.workspaces.items()
    )
    return UsageTotals(workspaces=workspaces, total=_total(totals.total))
