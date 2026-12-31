import asyncio
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import assert_never

from orbit.agent.application.ports import ContainerPlace, StartedContainer
from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
    classify_step_exit,
    find_printed,
)
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts

COMMANDS_START = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)


class TickingClock:
    """A clock that reads :data:`COMMANDS_START` first and a second later on every read after."""

    def __init__(self) -> None:
        self.reads = 0

    def __call__(self) -> datetime:
        self.reads += 1
        return COMMANDS_START + timedelta(seconds=self.reads - 1)


class SteppedClock:
    """A clock reading each of ``seconds`` after :data:`COMMANDS_START` in turn."""

    def __init__(self, *seconds: int) -> None:
        self._readings = iter(seconds)

    def __call__(self) -> datetime:
        return COMMANDS_START + timedelta(seconds=next(self._readings))


class LoggedRuntime(FakeBuildRuntime):
    """A build runtime noting each container's start and stop in the shared :attr:`log`."""

    def __init__(self, log: list[str], start_failure: str | None = None) -> None:
        super().__init__(start_failure=start_failure)
        self.log = log

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        started = await super().start(spec)
        self.log.append(f"start {started.container_id}")
        return started

    async def stop(self, container_id: str) -> None:
        await super().stop(container_id)
        self.log.append(f"stop {container_id}")


def redirect_output(
    place: ContainerPlace, outcome: StepOutcome, checkouts: FakeCheckouts
) -> StepOutcome:
    """What a command's step comes to once what ``outcome`` says it printed is written, as its
    container writes it, to the output file ``place`` names in the last tmp workroom of
    ``checkouts``; a step that didn't start writes nothing."""
    path = place.output_file
    assert path is not None
    match outcome:
        case StepPassed(output=output):
            checkouts.write_in_tmp(path, output.encode())
            return StepPassed("")
        case StepFailed(exit_status=int() as status):
            checkouts.write_in_tmp(path, find_printed(outcome).encode())
            return classify_step_exit(status, "")
        case StepFailed():
            return outcome
        case StepKilled():
            checkouts.write_in_tmp(path, find_printed(outcome).encode())
            return classify_step_exit(-signal.SIGKILL, "")
        case unexpected:
            assert_never(unexpected)


@dataclass(frozen=True)
class RanStep:
    step: VerificationStep
    root: str
    place: ContainerPlace


class RecordedSteps:
    """A command runner noting each run in :attr:`runs` and the shared :attr:`log`, passing with
    ``ok`` unless :attr:`outcome` says otherwise, its output written to its file in ``checkouts``
    as :func:`redirect_output` writes it; while :attr:`gate` is set, each run waits for it after
    writing :attr:`printed_first` to the file."""

    def __init__(self, log: list[str], checkouts: FakeCheckouts) -> None:
        self.log = log
        self.checkouts = checkouts
        self.outcome: StepOutcome = StepPassed("ok")
        self.runs: list[RanStep] = []
        self.gate: asyncio.Event | None = None
        self.printed_first = b""

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs.append(RanStep(step, root, place))
        self.log.append(f"run {step.command[-1]}")
        if self.gate is not None:
            assert place.output_file is not None
            self.checkouts.write_in_tmp(place.output_file, self.printed_first)
            await self.gate.wait()
        return redirect_output(place, self.outcome, self.checkouts)


class NotedHold:
    """A hold of memory noting each hold and release in the shared :attr:`log`; while :attr:`gate`
    is set, each hold waits for it first."""

    def __init__(self, log: list[str]) -> None:
        self.log = log
        self.gate: asyncio.Event | None = None

    @asynccontextmanager
    async def __call__(self, limit: Memory | None) -> AsyncIterator[None]:
        self.log.append(f"waiting for {None if limit is None else limit.megabytes}")
        if self.gate is not None:
            await self.gate.wait()
        self.log.append("held")
        try:
            yield
        finally:
            self.log.append("released")


class GatedSleep:
    """A sleep noting each length it's asked for in :attr:`asked`, ending once :attr:`gate` is
    set."""

    def __init__(self) -> None:
        self.asked: list[timedelta] = []
        self.gate = asyncio.Event()

    async def __call__(self, duration: timedelta) -> None:
        self.asked.append(duration)
        await self.gate.wait()
