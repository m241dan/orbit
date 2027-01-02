from datetime import timedelta

from orbit.execution.readiness import Exited, Ready, TimedOut, wait_until_ready

INTERVAL = timedelta(seconds=2)


class Service:
    """A started process that exits before probe ``exits_at``, if given, and answers from probe
    ``ready_at``, if given, noting each check, probe and sleep in order."""

    def __init__(self, ready_at: int | None = None, exits_at: int | None = None) -> None:
        self.ready_at = ready_at
        self.exits_at = exits_at
        self.steps: list[str] = []
        self.probes = 0

    def is_exited(self) -> bool:
        self.steps.append("exited?")
        return self.exits_at is not None and self.probes + 1 >= self.exits_at

    async def is_ready(self) -> bool:
        self.probes += 1
        self.steps.append("probe")
        return self.ready_at is not None and self.probes >= self.ready_at

    async def sleep(self, duration: timedelta) -> None:
        self.steps.append(f"sleep {duration.total_seconds():g}")


async def wait(service: Service, tries: int = 3) -> Ready | Exited | TimedOut:
    return await wait_until_ready(
        service.is_exited, service.is_ready, tries, INTERVAL, service.sleep
    )


async def test_a_first_probe_that_succeeds_is_ready_without_sleeping() -> None:
    service = Service(ready_at=1)

    assert await wait(service) == Ready()
    assert service.steps == ["exited?", "probe"]


async def test_probing_stops_at_the_first_success() -> None:
    service = Service(ready_at=2)

    assert await wait(service, tries=5) == Ready()
    assert service.steps == ["exited?", "probe", "sleep 2", "exited?", "probe"]


async def test_an_exit_before_a_probe_is_reported_without_probing_again() -> None:
    service = Service(exits_at=2)

    assert await wait(service) == Exited()
    assert service.steps == ["exited?", "probe", "sleep 2", "exited?"]


async def test_an_exit_before_the_first_probe_runs_no_probe() -> None:
    service = Service(exits_at=1)

    assert await wait(service) == Exited()
    assert service.steps == ["exited?"]


async def test_running_out_of_tries_times_out_after_sleeping_after_each_probe() -> None:
    service = Service()

    assert await wait(service, tries=2) == TimedOut()
    assert service.steps == ["exited?", "probe", "sleep 2", "exited?", "probe", "sleep 2"]


async def test_no_tries_times_out_at_once() -> None:
    service = Service(ready_at=1)

    assert await wait(service, tries=0) == TimedOut()
    assert service.steps == []
