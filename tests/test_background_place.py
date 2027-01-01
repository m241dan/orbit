import asyncio
from collections.abc import Callable
from datetime import timedelta

import pytest

from orbit.agent.application.background_place import MachinePlace
from orbit.agent.application.container_memory import UNLIMITED, ContainerMemory
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.ports import (
    RoundEnd,
    RoundRequest,
    RoundStart,
    RunStep,
    StepRunner,
    TreeFailed,
)
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.domain.background_tests import BACKGROUND_SECONDS_VARIABLE, ROUND_OVERTIME
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.memory import Memory, MemoryHolding, convert_megabytes
from orbit.agent.domain.mounts import KEPT_TARGET
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    VerificationStep,
)
from orbit.tracing import AttributeKey, SpanName
from tests.agent_fakes import START, FakeTree, Steps
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR, prove_habitat
from tests.local_runtime import LocalRuntime
from tests.memory_fakes import SHARED_GATE, RankedMemory, as_pod
from tests.round_fakes import CountingTree, FakeSleep, HeldSteps, Starts
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

SMOKE = VerificationStep("Smoke", ("smoke",))
SOAK = VerificationStep("Soak", ("soak",))
LENGTH = timedelta(minutes=30)
REQUEST = RoundRequest("ws", "fast", (SMOKE, SOAK), LENGTH)
CHECKOUT = "/state/checkouts/ws/background-fast"
KEPT = "/state/checkouts/ws/kept-fast"
AGENT = "background-fast"
LIMIT = convert_megabytes(4096)


def untraced(run_step: RunStep) -> RunStep:
    return run_step


async def find_capacity() -> Memory:
    return convert_megabytes(8192)


class Place:
    """A machine place over ``tree`` running steps by ``steps`` in containers of the proven
    habitat, recorded in :attr:`runtime`, with checkouts in :attr:`checkouts`, memory from
    :attr:`memory` and its overtime timed by :attr:`sleep`, its steps' runners wrapped by
    ``trace_steps``."""

    def __init__(
        self,
        steps: StepRunner,
        tree: FakeTree | None = None,
        memory: ContainerMemory = UNLIMITED,
        trace_steps: Callable[[RunStep], RunStep] = untraced,
    ) -> None:
        self.tree = tree or FakeTree()
        self.runtime = LocalRuntime()
        self.checkouts = FakeCheckouts()
        self.memory = memory
        self.sleep = FakeSleep()
        self.starts = Starts()
        record = prove_habitat("ws", None, ("Dockerfile",))
        site = ContainerSite(
            RunSite(self.runtime, addresses=RunAddresses()),
            "ws",
            LOCAL_MIRROR,
            lambda: record,
            self.checkouts,
        )
        self.place = MachinePlace(
            self.tree,
            steps,
            StepImages(site),
            lambda: self.memory,
            LIMIT,
            lambda: START,
            self.sleep,
            trace_steps,
        )

    async def run(self, request: RoundRequest = REQUEST) -> RoundEnd:
        return await self.place.run(request, self.starts)

    def start(self, request: RoundRequest = REQUEST) -> asyncio.Task[RoundEnd]:
        return asyncio.create_task(self.run(request))


class Filled:
    """Two containers of another workspace holding all of ``memory``'s capacity, ranked ahead,
    until :meth:`free`."""

    def __init__(self, memory: ContainerMemory) -> None:
        self.memory = memory
        self.freed = asyncio.Event()
        self.holding: list[str] = []
        self.tasks = [asyncio.create_task(self._hold(name)) for name in ("a", "b")]

    async def _hold(self, member: str) -> None:
        async with self.memory.hold("other", member, None, LIMIT, as_pod("ahead")):
            self.holding.append(member)
            await self.freed.wait()

    async def free(self) -> None:
        self.freed.set()
        await asyncio.wait_for(asyncio.gather(*self.tasks), 5)


async def fill(memory: ContainerMemory) -> Filled:
    filled = Filled(memory)
    await eventually(lambda: len(filled.holding) == 2)
    return filled


async def test_a_round_whose_steps_pass_finishes_on_the_base_commit_started_once() -> None:
    steps = Steps(True, True)
    place = Place(steps)

    ended = await place.run()

    assert ended == RoundEnd("finished", "base")
    assert place.starts.heard == [RoundStart("base", START)]
    assert steps.runs == ["Smoke", "Soak"]
    assert (place.checkouts.made, place.checkouts.dropped) == ([(CHECKOUT, "base")], [CHECKOUT])


async def test_a_rounds_steps_are_traced_as_children_of_the_span_current_as_it_runs() -> None:
    traced = Traced()
    place = Place(Steps(True, True), trace_steps=SetTracing(traced.telemetry, "ws").trace_steps)

    with traced.telemetry.span("round"):
        await place.run()

    [parent] = traced.spans("round")
    assert parent.context is not None
    steps = traced.spans(SpanName.VERIFY_STEP)
    assert [(span.attributes or {})[AttributeKey.VERIFY_STEP_NAME] for span in steps] == [
        "Smoke",
        "Soak",
    ]
    assert {span.parent.span_id for span in steps if span.parent} == {parent.context.span_id}
    assert all(span.parent is not None for span in steps)


async def test_a_round_runs_in_the_sets_kept_folder() -> None:
    place = Place(Steps(True, True))

    await place.run()

    kept = [
        bind
        for _, spec in place.runtime.started
        for bind in spec.binds
        if bind.target == KEPT_TARGET
    ]
    assert [bind.source for bind in kept] == [KEPT, KEPT]


async def test_a_step_exiting_75_leaves_more_to_do() -> None:
    place = Place(Steps(True, StepFailed("more to do", 75)))

    assert await place.run() == RoundEnd("more", "base")


async def test_a_step_exiting_2_breaks_the_round_with_its_output() -> None:
    steps = Steps(StepFailed("3 tests failed", 2), True)
    place = Place(steps)

    assert await place.run() == RoundEnd("broken", "base", "3 tests failed")
    assert steps.runs == ["Smoke"]


async def test_a_killed_step_breaks_the_round_and_runs_once() -> None:
    steps = Steps(StepKilled("killed"))
    place = Place(steps)

    assert await place.run() == RoundEnd("broken", "base", "killed")
    assert steps.runs == ["Smoke"]


async def test_a_failing_setup_breaks_the_round_before_any_step() -> None:
    tree = FakeTree()
    tree.setup = Setup(command=("make", "deps"))
    steps = Steps(StepFailed("no deps", 1))
    place = Place(steps, tree)

    assert await place.run() == RoundEnd("broken", "base", "no deps")
    assert steps.runs == ["setup"]


async def test_a_passing_setup_runs_writable_before_the_steps() -> None:
    tree = FakeTree()
    tree.setup = Setup(command=("make", "deps"))
    steps = Steps(True, True, True)
    place = Place(steps, tree)

    assert await place.run() == RoundEnd("finished", "base")
    assert steps.runs == ["setup", "Smoke", "Soak"]


async def test_every_container_is_told_the_rounds_length_in_whole_seconds() -> None:
    tree = FakeTree()
    tree.setup = Setup(command=("make", "deps"))
    place = Place(Steps(True, True, True), tree)

    await place.run()

    assert [spec.env.get(BACKGROUND_SECONDS_VARIABLE) for _, spec in place.runtime.started] == [
        "1800",
        "1800",
        "1800",
    ]


async def test_a_round_past_its_overtime_is_stopped_as_overtime() -> None:
    steps = HeldSteps()
    place = Place(steps)
    running = place.start()
    await asyncio.wait_for(steps.started.wait(), 5)

    place.sleep.released.set()
    ended = await asyncio.wait_for(running, 5)

    assert ended == RoundEnd("overtime", "base")
    assert steps.cancelled == ["Smoke"]
    assert place.sleep.lengths == [LENGTH + ROUND_OVERTIME]
    assert place.checkouts.dropped == [CHECKOUT]


async def test_a_round_waiting_for_memory_starts_only_once_it_holds_it() -> None:
    memory = ContainerMemory(SHARED_GATE, find_capacity)
    tree = CountingTree()
    place = Place(Steps(True, True), tree, memory)
    filled = await fill(memory)
    running = place.start()
    await eventually(lambda: memory.find_waits("ws", AGENT) != ())

    waited = (tuple(place.starts.heard), tree.base_reads)
    await filled.free()
    ended = await asyncio.wait_for(running, 5)

    assert waited == ((), 0)
    assert ended == RoundEnd("finished", "base")
    assert (place.starts.heard, tree.base_reads) == ([RoundStart("base", START)], 1)


async def test_a_round_cancelled_while_waiting_for_memory_leaves_the_line_holding_nothing() -> None:
    memory = ContainerMemory(SHARED_GATE, find_capacity)
    tree = CountingTree()
    place = Place(Steps(), tree, memory)
    filled = await fill(memory)
    running = place.start()
    await eventually(lambda: memory.find_waits("ws", AGENT) != ())

    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    await filled.free()

    assert memory.find_waits("ws", AGENT) == ()
    assert (place.starts.heard, tree.base_reads) == ([], 0)
    async with (
        asyncio.timeout(5),
        memory.hold("other", "all", None, LIMIT + LIMIT, as_pod("ahead")),
    ):
        pass


async def test_a_round_cancelled_mid_step_stops_it_drops_the_checkout_and_frees_memory() -> None:
    memory = ContainerMemory(SHARED_GATE, find_capacity)
    steps = HeldSteps()
    place = Place(steps, memory=memory)
    running = place.start()
    await asyncio.wait_for(steps.started.wait(), 5)

    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert steps.cancelled == ["Smoke"]
    assert place.checkouts.dropped == [CHECKOUT]
    assert place.runtime.containers == {}
    async with (
        asyncio.timeout(5),
        memory.hold("other", "all", None, LIMIT + LIMIT, as_pod("ahead")),
    ):
        pass


async def test_a_checkout_git_refuses_breaks_the_round_with_gits_reason() -> None:
    place = Place(Steps())
    place.checkouts.make_failure = "fatal: bad object base"

    assert await place.run() == RoundEnd("broken", "base", "fatal: bad object base")


async def test_a_base_commit_git_cant_read_breaks_the_round_unstarted() -> None:
    tree = FakeTree()
    tree.failures["base_commit"] = TreeFailed("fatal: no branch")
    place = Place(Steps(), tree)

    assert await place.run() == RoundEnd("broken", None, "fatal: no branch")
    assert place.starts.heard == []


async def test_a_round_holds_its_memory_at_the_last_rank() -> None:
    memory = RankedMemory()
    place = Place(Steps(True, True), memory=memory)

    await place.run()

    assert memory.ranks == ["last"]


async def test_a_round_holds_its_memory_as_a_round_lending_nothing() -> None:
    memory = RankedMemory()
    place = Place(Steps(True, True), memory=memory)

    await place.run()

    assert memory.holdings == [MemoryHolding("last", "round", "lends_nothing")]
