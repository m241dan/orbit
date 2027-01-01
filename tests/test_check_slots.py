import asyncio

import pytest

from orbit.agent.application.check_slots import BACKGROUND, UNCAPPED, CheckSeat, CheckSlots
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.domain.activity import CheckPlace
from orbit.agent.domain.memory import Memory, convert_megabytes
from tests.memory_fakes import SHARED_GATE, as_pod, as_turn
from tests.waiting import eventually


async def waiting(slots: CheckSlots, workspace: str, session: str = "s") -> asyncio.Task[bool]:
    task = asyncio.create_task(slots.acquire(workspace, session))
    await asyncio.sleep(0)
    assert slots.position(workspace, session) is not None
    return task


async def test_two_take_slots_at_once_and_a_third_waits_until_one_is_given_back() -> None:
    slots = CheckSlots(2)

    assert await slots.acquire("a", "s")
    assert await slots.acquire("b", "s")
    third = await waiting(slots, "c")
    assert slots.position("c", "s") == 1
    slots.release()
    assert await third
    assert slots.taken == 2


async def test_no_cap_never_waits() -> None:
    slots = CheckSlots(0)

    for _ in range(10):
        assert await slots.acquire("a", "s")

    assert slots.open


async def test_dropping_a_workspace_removes_its_places() -> None:
    slots = CheckSlots(1)
    await slots.acquire("a", "s")
    first, second = await waiting(slots, "b", "s"), await waiting(slots, "b", BACKGROUND)
    slots.drop("b")

    assert not await first
    assert not await second
    assert slots.waiting == 0


def seat_of(slots: CheckSlots, workspace: str, session: str = "s") -> CheckSeat:
    return CheckSeat(lambda: slots, workspace, lambda: session)


async def test_a_seat_holds_a_slot_for_its_block_and_gives_it_back() -> None:
    slots = CheckSlots(1)
    seat = seat_of(slots, "a")

    async with seat.hold("ahead"):
        assert seat.busy == 1
    assert slots.taken == 0


async def test_a_seat_gives_its_slot_back_when_the_block_fails() -> None:
    slots = CheckSlots(1)

    with pytest.raises(RuntimeError):
        async with seat_of(slots, "a").hold("ahead"):
            raise RuntimeError("the step broke")
    assert slots.taken == 0


async def test_a_seat_waits_in_line_saying_where() -> None:
    slots = CheckSlots(1)
    seat = seat_of(slots, "b")
    entered = asyncio.Event()

    async def hold() -> None:
        async with seat.hold("ahead"):
            entered.set()

    await slots.acquire("a", "s")
    held = asyncio.create_task(hold())
    await asyncio.sleep(0)

    assert seat.position == 1
    slots.release()
    await held
    assert entered.is_set()
    assert seat.position is None
    assert slots.taken == 0


async def test_a_seat_whose_place_is_dropped_ends_cancelled_running_nothing() -> None:
    slots = CheckSlots(1)
    seat = seat_of(slots, "b")
    ran: list[str] = []

    async def hold() -> None:
        async with seat.hold("ahead"):
            ran.append("step")

    await slots.acquire("a", "s")
    held = asyncio.create_task(hold())
    await asyncio.sleep(0)
    seat.drop()

    with pytest.raises(asyncio.CancelledError):
        await held
    assert ran == []
    assert slots.taken == 1


async def test_the_uncapped_seat_never_waits() -> None:
    async with UNCAPPED.hold("ahead"), UNCAPPED.hold("ahead"):
        assert UNCAPPED.position is None


async def test_a_seats_places_say_which_task_waits_in_each_in_line_order() -> None:
    slots = CheckSlots(1)
    seat = seat_of(slots, "b")
    await slots.acquire("a", "s")
    lane = asyncio.create_task(seat.acquire("t4"))
    other = await waiting(slots, "c")
    work = asyncio.create_task(seat.acquire("t1"))
    await asyncio.sleep(0)

    assert seat.places == (CheckPlace("t4", 1), CheckPlace("t1", 3))
    seat.drop()
    assert not await lane
    assert not await work
    slots.drop("c")
    assert not await other


async def test_a_place_no_task_asked_for_has_no_task() -> None:
    slots = CheckSlots(1)
    seat = seat_of(slots, "b")
    await slots.acquire("a", "s")
    held = asyncio.create_task(seat.acquire())
    await asyncio.sleep(0)

    assert seat.places == (CheckPlace(None, 1),)
    seat.drop()
    assert not await held


LIMIT = convert_megabytes(4096)


async def find_two_limits() -> Memory:
    return LIMIT + LIMIT


class Runner:
    """Workspace ``a``'s session ``s`` on a runner with room for two containers and one check
    slot, its coder's and prover's turns, ``coder`` and ``prover``, each holding a container."""

    def __init__(self) -> None:
        self.slots = CheckSlots(1)
        self.memory = ContainerMemory(SHARED_GATE, find_two_limits)
        self.seat = CheckSeat(lambda: self.slots, "a", lambda: "s", lambda: self.memory, LIMIT)
        self.turns = {
            task: self.memory.hold("a", "s", task, LIMIT, as_turn("ahead")) for task in TURNS
        }

    async def start(self) -> Runner:
        for turn in self.turns.values():
            await turn.__aenter__()
        return self

    async def end_turn(self, task_id: str) -> None:
        await self.turns.pop(task_id).__aexit__(None, None, None)

    async def end(self) -> None:
        for task_id in list(self.turns):
            await self.end_turn(task_id)


TURNS = ("coder", "prover")


class Run:
    """A run holding ``seat`` for ``asker`` until :meth:`finish`; :attr:`running` is set once it
    holds it."""

    def __init__(self, seat: CheckSeat, asker: str | None) -> None:
        self.running = asyncio.Event()
        self._finished = asyncio.Event()
        self.task = asyncio.create_task(self._hold(seat, asker))

    async def _hold(self, seat: CheckSeat, asker: str | None) -> None:
        async with seat.hold("ahead", asker):
            self.running.set()
            await self._finished.wait()

    async def finish(self) -> None:
        await asyncio.wait_for(self.running.wait(), 5)
        self._finished.set()
        await asyncio.wait_for(self.task, 5)


async def ran_one_after_the_other(runner: Runner, first: str, second: str) -> None:
    earlier, later = Run(runner.seat, first), Run(runner.seat, second)
    await asyncio.wait_for(earlier.running.wait(), 5)
    await eventually(lambda: runner.seat.position == 1)
    await earlier.finish()
    await later.finish()


@pytest.mark.parametrize(("first", "second"), [("prover", "coder"), ("coder", "prover")])
async def test_a_proof_and_a_check_asked_while_two_turns_fill_the_memory_both_run(
    first: str, second: str
) -> None:
    runner = await Runner().start()

    await ran_one_after_the_other(runner, first, second)

    await runner.end()
    assert runner.slots.taken == 0


async def test_a_proof_and_a_check_run_while_another_provers_turn_waits_for_memory() -> None:
    runner = await Runner().start()
    other_turn = runner.memory.hold("a", "s", "prover-2", LIMIT, as_turn("ahead"))
    entering = asyncio.create_task(other_turn.__aenter__())
    await eventually(lambda: runner.memory.find_waits("a", "s") != ())

    await ran_one_after_the_other(runner, "prover", "coder")

    assert not entering.done()
    await runner.end_turn("prover")
    await asyncio.wait_for(entering, 5)
    await other_turn.__aexit__(None, None, None)
    await runner.end()


async def test_a_run_with_no_asker_waits_for_memory_holding_no_slot_while_a_check_goes_first() -> (
    None
):
    runner = await Runner().start()
    landed = Run(runner.seat, None)
    await eventually(lambda: runner.memory.find_waits("a", "s") != ())

    check = Run(runner.seat, "coder")
    await asyncio.wait_for(check.running.wait(), 5)

    assert (runner.slots.taken, runner.seat.position) == (1, None)
    assert not landed.running.is_set()
    await check.finish()
    await runner.end_turn("prover")
    await landed.finish()
    await runner.end()


async def test_a_run_cancelled_while_waiting_for_memory_holds_nothing_and_leaves_both_lines() -> (
    None
):
    runner = await Runner().start()
    landed = Run(runner.seat, None)
    await eventually(lambda: runner.memory.find_waits("a", "s") != ())

    landed.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await landed.task

    assert runner.memory.find_waits("a", "s") == ()
    assert (runner.slots.taken, runner.slots.waiting) == (0, 0)
    await runner.end()
    await whole_capacity_passes(runner)


async def test_a_run_cancelled_while_waiting_for_the_slot_gives_its_memory_to_the_next() -> None:
    runner = await Runner().start()
    await runner.end_turn("prover")
    check = Run(runner.seat, "coder")
    await asyncio.wait_for(check.running.wait(), 5)
    setup = Run(runner.seat, None)
    await eventually(lambda: runner.seat.position == 1)
    landed = Run(runner.seat, None)
    await eventually(lambda: runner.memory.find_waits("a", "s") != ())

    setup.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await setup.task

    await eventually(lambda: runner.memory.find_waits("a", "s") == ())
    await eventually(lambda: runner.seat.position == 1)
    await check.finish()
    await landed.finish()
    await runner.end()
    await whole_capacity_passes(runner)


async def test_a_dropped_place_in_the_slots_line_gives_its_memory_back_and_ends_cancelled() -> None:
    runner = await Runner().start()
    check = Run(runner.seat, "coder")
    await asyncio.wait_for(check.running.wait(), 5)
    proof = Run(runner.seat, "prover")
    await eventually(lambda: runner.seat.position == 1)

    runner.slots.drop("a", "s")

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(proof.task, 5)
    await check.finish()
    await runner.end()
    await whole_capacity_passes(runner)


async def test_a_seat_dropped_ends_its_waits_for_memory_and_for_a_slot() -> None:
    runner = await Runner().start()
    check = Run(runner.seat, "coder")
    await asyncio.wait_for(check.running.wait(), 5)
    proof = Run(runner.seat, "prover")
    landed = Run(runner.seat, None)
    await eventually(lambda: runner.seat.position == 1 and runner.memory.find_waits("a", "s"))

    runner.seat.drop()

    for dropped in (proof, landed):
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(dropped.task, 5)
    assert runner.memory.find_waits("a", "s") == ()
    await check.finish()
    await runner.end()
    await whole_capacity_passes(runner)


async def whole_capacity_passes(runner: Runner) -> None:
    """Hold the whole capacity at once, which passes only once nothing is held or lent."""
    async with (
        asyncio.timeout(5),
        runner.memory.hold("a", "s", "x", LIMIT + LIMIT, as_pod("ahead")),
    ):
        assert runner.memory.find_waits("a", "s") == ()
    async with asyncio.timeout(5), runner.seat.hold("ahead", "coder"):
        assert runner.slots.taken == 1
