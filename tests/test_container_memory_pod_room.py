import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace

from hypothesis import example, given
from hypothesis import strategies as st

from orbit.agent.application.check_slots import CheckSeat, CheckSlots
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.ports import FindCapacity
from orbit.agent.domain.memory import (
    Memory,
    MemoryGate,
    MemoryHolding,
    MemoryRank,
    MemorySizes,
    choose_turn_lending,
    convert_megabytes,
    count_pod_memory,
)
from orbit.protocol.models import WorkspaceLevel
from tests.loop_quiet import quiet_within

QUIET = 5

ROUND = MemoryHolding("last", "round", "lends_nothing")


@dataclass(frozen=True)
class Coder:
    """A coder's turn at ``level`` and ``rank``, running ``checks`` checks one after another
    while it holds its memory."""

    level: WorkspaceLevel
    rank: MemoryRank
    checks: int


@dataclass(frozen=True)
class Pod:
    """A check of no turn's, or of a pair's two sides held as one."""

    rank: MemoryRank
    sides: int


@dataclass(frozen=True)
class Round:
    pass


type Job = Coder | Pod | Round


@dataclass(frozen=True)
class Machine:
    capacity: Memory
    sizes: MemorySizes
    max_checks: int
    local_pods: int | None
    jobs: tuple[Job, ...]
    gaps: tuple[int, ...]


ranks = st.sampled_from(("ahead", "behind"))

jobs = st.one_of(
    st.builds(Coder, st.sampled_from(("write", "shell")), ranks, st.integers(0, 2)),
    st.builds(Pod, ranks, st.integers(1, 2)),
    st.builds(Round),
)


@st.composite
def machines(draw: st.DrawFn) -> Machine:
    pod, agent = draw(st.integers(1024, 4096)), draw(st.integers(256, 2048))
    capacity = draw(st.integers(512, agent + 3 * pod))
    drawn = draw(st.lists(jobs, min_size=1, max_size=8))
    gaps = draw(st.lists(st.integers(0, 3), min_size=len(drawn), max_size=len(drawn)))
    sizes = MemorySizes(_mb(pod), _mb(agent), _mb(agent))
    max_checks, local_pods = draw(st.integers(1, 3)), draw(st.none() | st.integers(1, 3))
    return Machine(_mb(capacity), sizes, max_checks, local_pods, tuple(drawn), tuple(gaps))


class PodCount:
    def __init__(self) -> None:
        self.running = 0
        self.peak = 0

    @contextmanager
    def run(self) -> Iterator[None]:
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            yield
        finally:
            self.running -= 1


@dataclass(frozen=True)
class Place:
    memory: ContainerMemory
    seat: CheckSeat
    sizes: MemorySizes
    started: set[int]
    pods: PodCount


async def run_job(place: Place, at: int, job: Job) -> None:
    match job:
        case Coder():
            await _run_coder(place, at, job)
        case Pod(rank, sides):
            limit = count_pod_memory([place.sizes.pod] * sides)
            async with replace(place.seat, limit=limit).hold(rank):
                place.started.add(at)
                with place.pods.run():
                    await _work()
        case Round():
            async with place.memory.hold("w", f"round-{at}", None, place.sizes.pod, ROUND):
                place.started.add(at)
                await _work()


async def _run_coder(place: Place, at: int, coder: Coder) -> None:
    limit = place.sizes.pod if coder.level == "shell" else place.sizes.agent
    holding = MemoryHolding(coder.rank, "agent", choose_turn_lending(coder.level))
    async with place.memory.hold("w", "s", f"t{at}", limit, holding):
        place.started.add(at)
        for _ in range(coder.checks):
            async with place.seat.hold("ahead", f"t{at}"):
                with place.pods.run():
                    await _work()


async def _work() -> None:
    for _ in range(3):
        await asyncio.sleep(0)


async def _arrive(place: Place, at: int, job: Job, gap: int) -> asyncio.Task[None]:
    task = asyncio.create_task(run_job(place, at, job))
    for _ in range(gap):
        await asyncio.sleep(0)
    return task


async def run_machine(machine: Machine) -> tuple[set[int], int, int]:
    memory = ContainerMemory(
        MemoryGate("pod_room", machine.sizes, machine.local_pods), _capacity_of(machine)
    )
    slots = CheckSlots(machine.max_checks)
    seat = CheckSeat(lambda: slots, "w", lambda: "s", lambda: memory, machine.sizes.pod)
    place = Place(memory, seat, machine.sizes, set(), PodCount())
    running = [
        await _arrive(place, at, job, gap)
        for at, (job, gap) in enumerate(zip(machine.jobs, machine.gaps, strict=True))
    ]
    await quiet_within(QUIET)
    done = sum(1 for task in running if task.done())
    for task in running:
        task.cancel()
    await asyncio.gather(*running, return_exceptions=True)
    return place.started, done, place.pods.peak


@given(machines())
def test_every_coder_pod_pair_and_round_starts_and_finishes_on_the_pod_room_line(
    machine: Machine,
) -> None:
    started, done, _ = asyncio.run(run_machine(machine))

    assert started == set(range(len(machine.jobs)))
    assert done == len(machine.jobs)


@given(machines())
@example(
    Machine(
        convert_megabytes(512),
        MemorySizes(convert_megabytes(1024), convert_megabytes(256), convert_megabytes(256)),
        2,
        1,
        (Coder("shell", "ahead", 1), Pod("ahead", 1)),
        (0, 0),
    )
)
def test_no_more_pods_than_local_pods_ever_run_at_once_on_the_pod_room_line(
    machine: Machine,
) -> None:
    _, _, peak = asyncio.run(run_machine(machine))

    assert machine.local_pods is None or peak <= machine.local_pods


def _capacity_of(machine: Machine) -> FindCapacity:
    async def find() -> Memory:
        return machine.capacity

    return find


def _mb(megabytes: int) -> Memory:
    return convert_megabytes(megabytes)
