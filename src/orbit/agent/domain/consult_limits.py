from dataclasses import dataclass, replace

HOUR = 3600.0


@dataclass(frozen=True)
class ConsultCount:
    asked: tuple[float, ...] = ()
    free_until: float = float("-inf")

    def recent(self, now: float) -> int:
        return sum(1 for time in self.asked if now - time < HOUR)

    def needs_approval(self, limit: int, now: float) -> bool:
        return limit > 0 and now >= self.free_until and self.recent(now) >= limit

    def counted(self, now: float) -> ConsultCount:
        kept = tuple(time for time in self.asked if now - time < HOUR)
        return replace(self, asked=(*kept, now))

    def freed(self, now: float) -> ConsultCount:
        return replace(self, free_until=now + HOUR)
