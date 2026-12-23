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


def counted(usage: Usage) -> Usage:
    return Usage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_creation_input_tokens=usage.cache_creation_input_tokens,
        cache_read_input_tokens=usage.cache_read_input_tokens,
        cost_usd=usage.cost_usd,
        credits=usage.credits,
    )


def earlier_spend(spent: Usage, recorded: Usage) -> Usage:
    mine, theirs = counted(spent).model_dump(), counted(recorded).model_dump()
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
        earlier = earlier_spend(usage, recorded.get(key, Usage()))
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


def _total(totals: SpendTotals) -> UsageTotal:
    return UsageTotal(today=totals.today, lifetime=totals.lifetime)


def totals_event(totals: UsageTotalsData) -> UsageTotals:
    workspaces = tuple(
        WorkspaceUsage(workspace=workspace, today=spend.today, lifetime=spend.lifetime)
        for workspace, spend in totals.workspaces.items()
    )
    return UsageTotals(workspaces=workspaces, total=_total(totals.total))
