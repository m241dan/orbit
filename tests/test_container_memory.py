"""The gate on containers' memory limits: a container's limit is held while what the runner can
give, less the limits held, is enough, the others waiting first come, first served, shown with
the memory left and their limit, until a container is removed; a wait cancelled holds nothing,
no limit or an unknown capacity waits for nothing, and a limit above the capacity runs alone; a
check asked for by a task whose turn holds a limit borrows it rather than waiting behind it."""

import asyncio
from contextlib import AbstractAsyncContextManager

import pytest

from orbit.agent.application.container_memory import UNLIMITED, ContainerMemory, hold_nothing
from orbit.agent.application.ports import RuntimeFailed
from orbit.agent.domain.memory import Memory, MemoryWait, convert_megabytes
from orbit.tracing import SpanEventName, use_span
from tests.habitat_fakes import EventSpan
from tests.waiting import eventually

LIMIT = 4096
"""Each container's memory limit, in MB."""

CAPACITY_FAILURE = "the runner didn't answer"
"""What a capacity that can't be found fails with."""


class FakeCapacity:
    """A runner's capacity of ``megabytes`` MB, failing to be found with
    :data:`CAPACITY_FAILURE` while :attr:`failing`; :attr:`finds` counts each time it's asked."""

    def __init__(self, megabytes: int = 8192) -> None:
        self.megabytes = megabytes
        self.failing = False
        self.finds = 0

    async def find(self) -> Memory:
        """The capacity, or a failure."""
        self.finds += 1
        if self.failing:
            raise RuntimeFailed(CAPACITY_FAILURE)
        return convert_megabytes(self.megabytes)


class Container:
    """A container of the ``a`` workspace's session ``s`` asked for by ``asker`` holding its
    ``megabytes`` at ``memory`` from :meth:`start` until :meth:`remove`; :attr:`started` is set
    once it holds them."""

    def __init__(self, memory: ContainerMemory, asker: str, megabytes: int | None = LIMIT) -> None:
        self.held = memory.hold("a", "s", asker, _mb(megabytes))
        self.started = asyncio.Event()
        self._removed = asyncio.Event()
        self.task: asyncio.Task[None] | None = None

    async def _live(self) -> None:
        async with self.held:
            self.started.set()
            await self._removed.wait()

    def start(self) -> asyncio.Task[None]:
        """Begin holding, in a task of its own, which this returns."""
        self.task = asyncio.create_task(self._live())
        return self.task

    async def remove(self) -> None:
        """End the hold, waiting until it has."""
        self._removed.set()
        assert self.task is not None
        await asyncio.wait_for(self.task, 5)


async def started(memory: ContainerMemory, asker: str, megabytes: int | None = LIMIT) -> Container:
    """A container that holds ``megabytes`` at ``memory``, once it does."""
    container = Container(memory, asker, megabytes)
    container.start()
    await asyncio.wait_for(container.started.wait(), 5)
    return container


async def waiting(memory: ContainerMemory, asker: str, megabytes: int = LIMIT) -> Container:
    """A container waiting at ``memory`` for ``megabytes``, once it waits."""
    container = Container(memory, asker, megabytes)
    container.start()
    await eventually(lambda: asker in [wait.task_id for wait in memory.find_waits("a", "s")])
    return container


def wait_of(asker: str, free: int, needed: int = LIMIT) -> MemoryWait:
    """The wait shown for ``asker``, with ``free`` MB left and ``needed`` MB its limit."""
    return MemoryWait(asker, convert_megabytes(free), convert_megabytes(needed))


def _mb(megabytes: int | None) -> Memory | None:
    """``megabytes`` MB of memory; none for no limit."""
    return None if megabytes is None else convert_megabytes(megabytes)


async def cancelled(container: Container) -> None:
    """Cancel ``container``'s task and wait until it has ended."""
    assert container.task is not None
    container.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await container.task


async def test_two_containers_start_at_once_and_a_third_waits_until_one_is_removed() -> None:
    memory = ContainerMemory(FakeCapacity().find)
    first, second = await started(memory, "t1"), await started(memory, "t2")
    third = await waiting(memory, "t3")

    assert memory.find_waits("a", "s") == (wait_of("t3", 0),)
    assert not third.started.is_set()
    await first.remove()
    await asyncio.wait_for(third.started.wait(), 5)
    assert memory.find_waits("a", "s") == ()
    await second.remove()
    await third.remove()


async def test_a_waiting_container_cancelled_leaves_the_line_holding_nothing() -> None:
    memory = ContainerMemory(FakeCapacity().find)
    first, _ = await started(memory, "t1"), await started(memory, "t2")
    third = await waiting(memory, "t3")

    await cancelled(third)
    await first.remove()

    assert memory.find_waits("a", "s") == ()
    later = await started(memory, "t4")
    await later.remove()


async def test_a_running_container_cancelled_gives_its_limit_back() -> None:
    memory = ContainerMemory(FakeCapacity().find)
    first, second = await started(memory, "t1"), await started(memory, "t2")
    third = await waiting(memory, "t3")

    await cancelled(first)

    await asyncio.wait_for(third.started.wait(), 5)
    await second.remove()
    await third.remove()


async def test_a_container_let_through_but_cancelled_before_it_starts_gives_its_limit_back() -> (
    None
):
    memory = ContainerMemory(FakeCapacity().find)
    first = memory.hold("a", "s", "t1", _mb(LIMIT))
    await first.__aenter__()
    second = await started(memory, "t2")
    third = await waiting(memory, "t3")
    fourth = await waiting(memory, "t4")
    assert third.task is not None

    await first.__aexit__(None, None, None)  # Lets the third through, without a step between.
    third.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await third.task

    await asyncio.wait_for(fourth.started.wait(), 5)
    assert not third.started.is_set()
    await second.remove()
    await fourth.remove()


async def test_a_later_container_doesnt_pass_one_waiting_before_it() -> None:
    memory = ContainerMemory(FakeCapacity().find)
    first = await started(memory, "t1")
    small = await started(memory, "t2", 2048)
    big = await waiting(memory, "t3")
    later = await waiting(memory, "t4", 1024)

    assert memory.find_waits("a", "s") == (wait_of("t3", 2048), wait_of("t4", 2048, 1024))
    await small.remove()
    await asyncio.wait_for(big.started.wait(), 5)
    assert memory.find_waits("a", "s") == (wait_of("t4", 0, 1024),)
    await first.remove()
    await asyncio.wait_for(later.started.wait(), 5)
    await big.remove()
    await later.remove()


async def test_a_waiting_head_cancelled_lets_the_next_through() -> None:
    memory = ContainerMemory(FakeCapacity().find)
    first = await started(memory, "t1")
    whole = await waiting(memory, "t2", 8192)
    small = await waiting(memory, "t3", 1024)

    await cancelled(whole)

    await asyncio.wait_for(small.started.wait(), 5)
    await first.remove()
    await small.remove()


async def test_a_container_without_a_limit_holds_nothing_and_never_waits() -> None:
    capacity = FakeCapacity()
    memory = ContainerMemory(capacity.find)
    holders = [await started(memory, f"t{number}", None) for number in range(3)]

    assert (memory.find_waits("a", "s"), capacity.finds) == ((), 0)
    for holder in holders:
        await holder.remove()


async def test_a_capacity_that_cant_be_found_lets_every_container_through_and_is_recorded() -> None:
    capacity = FakeCapacity()
    capacity.failing = True
    memory = ContainerMemory(capacity.find)

    with use_span(EventSpan("turn")) as span:
        holders = [await started(memory, f"t{number}") for number in range(3)]

    assert memory.find_waits("a", "s") == ()
    assert span.events[0] == (SpanEventName.HABITAT_CAPACITY_UNREAD, {"error": CAPACITY_FAILURE})
    for holder in holders:
        await holder.remove()


async def test_a_capacity_that_couldnt_be_found_is_found_again_at_the_next_hold() -> None:
    capacity = FakeCapacity()
    capacity.failing = True
    memory = ContainerMemory(capacity.find)
    unread = await started(memory, "t1")
    capacity.failing = False

    first, second = await started(memory, "t2"), await started(memory, "t3")
    third = await waiting(memory, "t4")

    assert capacity.finds == 2
    await first.remove()
    await asyncio.wait_for(third.started.wait(), 5)
    for holder in (unread, second, third):
        await holder.remove()


async def test_a_limit_above_the_capacity_runs_alone_once_nothing_is_held() -> None:
    memory = ContainerMemory(FakeCapacity().find)
    first = await started(memory, "t1", 1024)
    huge = await waiting(memory, "t2", 9000)
    after = await waiting(memory, "t3", 1024)

    await first.remove()
    await asyncio.wait_for(huge.started.wait(), 5)
    assert memory.find_waits("a", "s") == (wait_of("t3", 0, 1024),)
    await huge.remove()
    await asyncio.wait_for(after.started.wait(), 5)
    await after.remove()


async def test_a_change_is_noted_as_containers_start_and_stop_waiting_and_as_limits_free() -> None:
    changes: list[tuple[MemoryWait, ...]] = []
    memory = ContainerMemory(FakeCapacity().find)
    memory.changed = lambda: changes.append(memory.find_waits("a", "s"))
    first, second = await started(memory, "t1"), await started(memory, "t2")
    third = await waiting(memory, "t3")

    await first.remove()
    await asyncio.wait_for(third.started.wait(), 5)

    assert changes == [(wait_of("t3", 0),), ()]
    await second.remove()
    await third.remove()


async def test_a_sessions_waits_leave_out_other_sessions_and_workspaces() -> None:
    memory = ContainerMemory(FakeCapacity(LIMIT).find)
    first = await started(memory, "t1")
    other = memory.hold("b", "s", "t2", _mb(LIMIT))
    entering = asyncio.create_task(enter(other))
    await eventually(lambda: memory.find_waits("b", "s") != ())

    assert memory.find_waits("a", "s") == ()
    assert memory.find_waits("b", "s") == (wait_of("t2", 0),)
    entering.cancel()
    with pytest.raises(asyncio.CancelledError):
        await entering
    await first.remove()


async def enter(held: AbstractAsyncContextManager[None]) -> None:
    """Enter ``held`` and stay in it until cancelled."""
    async with held:
        await asyncio.Event().wait()


async def test_the_unlimited_gate_and_holding_nothing_never_wait() -> None:
    async with UNLIMITED.hold("a", "s", "t1", _mb(LIMIT)), hold_nothing(_mb(LIMIT)):
        assert UNLIMITED.find_waits("a", "s") == ()


@pytest.mark.parametrize("capacity", [LIMIT, 6144])
async def test_a_turns_own_check_borrows_the_turns_limit_and_passes_at_once(capacity: int) -> None:
    memory = ContainerMemory(FakeCapacity(capacity).find)
    turn = await started(memory, "t1")

    check = await started(memory, "t1")

    await check.remove()
    await turn.remove()


async def test_turns_filling_the_capacity_each_run_their_own_check_while_others_wait() -> None:
    memory = ContainerMemory(FakeCapacity(4 * LIMIT).find)
    turns = [await started(memory, f"t{number}") for number in range(4)]
    stranger = await waiting(memory, "x")

    checks = [await started(memory, f"t{number}") for number in range(4)]

    assert memory.find_waits("a", "s") == (wait_of("x", 0),)
    assert not stranger.started.is_set()
    for check in checks:
        await check.remove()
    assert not stranger.started.is_set()
    await turns[0].remove()
    await asyncio.wait_for(stranger.started.wait(), 5)
    for holder in (*turns[1:], stranger):
        await holder.remove()


async def test_a_nested_check_and_its_turn_ended_give_everything_back_to_the_next_in_line() -> None:
    memory = ContainerMemory(FakeCapacity(LIMIT).find)
    turn = await started(memory, "t1")
    next_in_line = await waiting(memory, "t2")
    check = await started(memory, "t1")

    await check.remove()
    assert not next_in_line.started.is_set()
    await turn.remove()

    await asyncio.wait_for(next_in_line.started.wait(), 5)
    await next_in_line.remove()
    whole = await started(memory, "t3")
    await whole.remove()


async def test_a_check_borrows_only_from_its_own_workspaces_task() -> None:
    memory = ContainerMemory(FakeCapacity(LIMIT).find)
    turn = await started(memory, "t1")
    other = asyncio.create_task(enter(memory.hold("b", "s", "t1", _mb(LIMIT))))
    await eventually(lambda: memory.find_waits("b", "s") != ())

    assert memory.find_waits("b", "s") == (wait_of("t1", 0),)
    other.cancel()
    with pytest.raises(asyncio.CancelledError):
        await other
    await turn.remove()


async def test_a_check_borrowing_part_of_its_limit_waits_for_the_rest_and_gives_back_both() -> None:
    memory = ContainerMemory(FakeCapacity(LIMIT).find)
    turn = await started(memory, "t1", 1024)
    other = await started(memory, "t2", 3072)
    check = await waiting(memory, "t1")

    assert memory.find_waits("a", "s") == (wait_of("t1", 0, 3072),)
    await cancelled(check)
    retried = await waiting(memory, "t1")
    await other.remove()
    await asyncio.wait_for(retried.started.wait(), 5)

    await retried.remove()
    await turn.remove()
    whole = await started(memory, "t3")
    await whole.remove()


async def test_a_task_whose_turn_was_removed_borrows_nothing_and_waits_behind_others() -> None:
    memory = ContainerMemory(FakeCapacity(LIMIT).find)
    turn = await started(memory, "t1")
    await turn.remove()
    other = await started(memory, "t2")

    later = await waiting(memory, "t1")

    assert memory.find_waits("a", "s") == (wait_of("t1", 0),)
    assert not later.started.is_set()
    await other.remove()
    await asyncio.wait_for(later.started.wait(), 5)
    await later.remove()
