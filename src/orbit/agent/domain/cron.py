from datetime import datetime, tzinfo

from cronsim import CronSim, CronSimError

CRON_FIELDS = 5

_ANY_TIME = datetime(2000, 1, 1)


def cron_problem(cron: str) -> str | None:
    """Why ``cron`` isn't a five-field cron expression that comes due, if it isn't. Cronsim
    passes some expressions that never match, such as ``0 0 */30 2 1#5``."""
    try:
        times = CronSim(cron, _ANY_TIME)
    except CronSimError as exc:
        return f"isn't a cron expression: {exc}."
    if len(cron.split()) != CRON_FIELDS:
        return "has six fields; cron takes five: minute, hour, day of month, month, day of week."
    return None if next(times, None) is not None else "never comes due."


def next_due(cron: str, after: datetime, zone: tzinfo) -> datetime:
    """The first time after ``after`` that ``cron`` comes due in ``zone``: a time daylight
    saving skips comes due as the clocks go forward, and one it repeats comes due once."""
    return next(CronSim(cron, after.astimezone(zone)))


def falls_due(cron: str, since: datetime, until: datetime, zone: tzinfo) -> bool:
    return next_due(cron, since, zone) <= until
