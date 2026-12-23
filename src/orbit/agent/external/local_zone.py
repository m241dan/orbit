from datetime import UTC, datetime, timedelta, tzinfo

_DAY = timedelta(days=1)


class LocalZone(tzinfo):
    """The machine's local time zone, following daylight saving as the C library gives it. A
    local time the clocks repeat or skip takes the offset before the change, or with ``fold=1``
    the one after, as :mod:`zoneinfo`'s zones do."""

    def utcoffset(self, dt: datetime | None) -> timedelta:
        if dt is None:
            return _offset_at(datetime.now(UTC).replace(tzinfo=None))
        return _offset_of(dt.replace(tzinfo=None), dt.fold)

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None

    def tzname(self, dt: datetime | None) -> str | None:
        instant = datetime.now(UTC) if dt is None else dt.astimezone(UTC)
        return instant.astimezone().tzname()

    def fromutc(self, dt: datetime) -> datetime:
        local = dt.replace(tzinfo=UTC).astimezone()
        wall = local.replace(tzinfo=None)
        repeated_after_change = int(_offset_of(wall, 0) != local.utcoffset())
        return wall.replace(tzinfo=self, fold=repeated_after_change)

    def __repr__(self) -> str:
        return "LocalZone()"


def _offset_at(instant: datetime) -> timedelta:
    return instant.replace(tzinfo=UTC).astimezone().utcoffset() or timedelta()


def _offset_of(wall: datetime, fold: int) -> timedelta:
    before, after = _offset_at(wall - _DAY), _offset_at(wall + _DAY)
    placing = [offset for offset in (before, after) if _offset_at(wall - offset) == offset]
    if len(placing) == 1:
        return placing[0]
    return after if fold else before
