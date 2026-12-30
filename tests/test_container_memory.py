import asyncio
from contextlib import AbstractAsyncContextManager

import pytest

from orbit.agent.application.container_memory import UNLIMITED, ContainerMemory
from orbit.agent.application.ports import RuntimeFailed
from orbit.agent.domain.memory import Memory, MemoryRank, MemoryWait, convert_megabytes
from orbit.tracing import AttributeKey, SpanEventName, use_span
from tests.habitat_fakes import EventSpan
from tests.memory_fakes import TODAYS_GATE, as_pod
from tests.waiting import eventually

LIMIT = 4096

CAPACITY_FAILURE = "the runner didn't answer"


class FakeCapacity:
    """A runner's capacity of ``megabytes`` MB, failing to be found with
    :data:`CAPACITY_FAILURE` while :attr:`failing`; :attr:`finds` counts each time it's asked."""

    def __init__(self, megabytes: int = 8192) -> None:
        self.megabytes = megabytes
        self.failing = False
        self.finds = 0

    async def find(self) -> Memory:
        self.finds += 1
        if self.failing:
            raise RuntimeFailed(CAPACITY_FAILURE)
        return convert_megabytes(self.megabytes)


class Container:
    """A container of the ``a`` workspace's session ``s`` asked for by ``asker`` holding its
    ``megabytes`` at ``memory``, waiting at ``rank``, from :meth:`start` until :meth:`remove`;
    :attr:`started` is set once it holds them."""

    def __init__(
        self,
        memory: ContainerMemory,
        asker: str,
        megabytes: int | None = LIMIT,
        rank: MemoryRank = "ahead",
    ) -> None:
        self.held = memory.hold("a", "s", asker, _mb(megabytes), as_pod(rank))
        self.started = asyncio.Event()
        self._removed = asyncio.Event()
        self.task: asyncio.Task[None] | None = None

    async def _live(self) -> None:
        async with self.held:
            self.started.set()
            await self._removed.wait()

    def start(self) -> asyncio.Task[None]:
        self.task = asyncio.create_task(self._live())
        return self.task

    async def remove(self) -> None:
        self._removed.set()
        assert self.task is not None
        await asyncio.wait_for(self.task, 5)


async def started(
    memory: ContainerMemory, asker: str, megabytes: int | None = LIMIT, rank: MemoryRank = "ahead"
) -> Container:
    container = Container(memory, asker, megabytes, rank)
    container.start()
    await asyncio.wait_for(container.started.wait(), 5)
    return container


async def waiting(
    memory: ContainerMemory, asker: str, megabytes: int = LIMIT, rank: MemoryRank = "ahead"
) -> Container:
    container = Container(memory, asker, megabytes, rank)
    container.start()
    await eventually(lambda: asker in [wait.task_id for wait in memory.find_waits("a", "s")])
    return container


def wait_of(asker: str, free: int, needed: int = LIMIT) -> MemoryWait:
    return MemoryWait(asker, convert_megabytes(free), convert_megabytes(needed))


def _mb(megabytes: int | None) -> Memory | None:
    return None if megabytes is None else convert_megabytes(megabytes)


async def cancelled(container: Container) -> None:
    assert container.task is not None
    container.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await container.task


async def test_two_containers_start_at_once_and_a_third_waits_until_one_is_removed() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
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
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
    first, _ = await started(memory, "t1"), await started(memory, "t2")
    third = await waiting(memory, "t3")

    await cancelled(third)
    await first.remove()

    assert memory.find_waits("a", "s") == ()
    later = await started(memory, "t4")
    await later.remove()


async def test_a_running_container_cancelled_gives_its_limit_back() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
    first, second = await started(memory, "t1"), await started(memory, "t2")
    third = await waiting(memory, "t3")

    await cancelled(first)

    await asyncio.wait_for(third.started.wait(), 5)
    await second.remove()
    await third.remove()


async def test_a_container_let_through_but_cancelled_before_it_starts_gives_its_limit_back() -> (
    None
):
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
    first = memory.hold("a", "s", "t1", _mb(LIMIT), as_pod("ahead"))
    await first.__aenter__()
    second = await started(memory, "t2")
    third = await waiting(memory, "t3")
    fourth = await waiting(memory, "t4")
    assert third.task is not None

    await first.__aexit__(None, None, None)
    third.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await third.task

    await asyncio.wait_for(fourth.started.wait(), 5)
    assert not third.started.is_set()
    await second.remove()
    await fourth.remove()


async def test_a_later_container_doesnt_pass_one_waiting_before_it() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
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
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
    first = await started(memory, "t1")
    whole = await waiting(memory, "t2", 8192)
    small = await waiting(memory, "t3", 1024)

    await cancelled(whole)

    await asyncio.wait_for(small.started.wait(), 5)
    await first.remove()
    await small.remove()


async def test_a_container_without_a_limit_holds_nothing_and_never_waits() -> None:
    capacity = FakeCapacity()
    memory = ContainerMemory(TODAYS_GATE, capacity.find)
    holders = [await started(memory, f"t{number}", None) for number in range(3)]

    assert (memory.find_waits("a", "s"), capacity.finds) == ((), 0)
    for holder in holders:
        await holder.remove()


async def test_a_capacity_that_cant_be_found_lets_every_container_through_and_is_recorded() -> None:
    capacity = FakeCapacity()
    capacity.failing = True
    memory = ContainerMemory(TODAYS_GATE, capacity.find)

    with use_span(EventSpan("turn")) as span:
        holders = [await started(memory, f"t{number}") for number in range(3)]

    assert memory.find_waits("a", "s") == ()
    assert span.events[0] == (
        SpanEventName.HABITAT_CAPACITY_UNREAD,
        {AttributeKey.ERROR_MESSAGE: CAPACITY_FAILURE},
    )
    for holder in holders:
        await holder.remove()


async def test_a_capacity_that_couldnt_be_found_is_found_again_at_the_next_hold() -> None:
    capacity = FakeCapacity()
    capacity.failing = True
    memory = ContainerMemory(TODAYS_GATE, capacity.find)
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
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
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
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
    memory.changed = lambda: changes.append(memory.find_waits("a", "s"))
    first, second = await started(memory, "t1"), await started(memory, "t2")
    third = await waiting(memory, "t3")

    await first.remove()
    await asyncio.wait_for(third.started.wait(), 5)

    assert changes == [(wait_of("t3", 0),), ()]
    await second.remove()
    await third.remove()


async def test_a_sessions_waits_leave_out_other_sessions_and_workspaces() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
    first = await started(memory, "t1")
    other = memory.hold("b", "s", "t2", _mb(LIMIT), as_pod("ahead"))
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


async def test_the_unlimited_gate_never_waits() -> None:
    async with UNLIMITED.hold("a", "s", "t1", _mb(LIMIT), as_pod("ahead")):
        assert UNLIMITED.find_waits("a", "s") == ()


@pytest.mark.parametrize("capacity", [LIMIT, 6144])
async def test_a_turns_own_check_borrows_the_turns_limit_and_passes_at_once(capacity: int) -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(capacity).find)
    turn = await started(memory, "t1")

    check = await started(memory, "t1")

    await check.remove()
    await turn.remove()


async def test_turns_filling_the_capacity_each_run_their_own_check_while_others_wait() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(4 * LIMIT).find)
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
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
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
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
    turn = await started(memory, "t1")
    other = asyncio.create_task(enter(memory.hold("b", "s", "t1", _mb(LIMIT), as_pod("ahead"))))
    await eventually(lambda: memory.find_waits("b", "s") != ())

    assert memory.find_waits("b", "s") == (wait_of("t1", 0),)
    other.cancel()
    with pytest.raises(asyncio.CancelledError):
        await other
    await turn.remove()


async def test_a_check_borrowing_part_of_its_limit_passes_at_once_past_the_capacity() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
    turn = await started(memory, "t1", 1024)
    other = await started(memory, "t2", 3072)
    check = await started(memory, "t1")
    stranger = await waiting(memory, "x", 1024)

    await other.remove()
    assert memory.find_waits("a", "s") == (wait_of("x", 0, 1024),)
    await check.remove()
    await asyncio.wait_for(stranger.started.wait(), 5)

    await stranger.remove()
    await turn.remove()
    whole = await started(memory, "t3")
    await whole.remove()


async def test_two_turns_each_run_a_check_above_their_own_limit() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(2 * LIMIT).find)
    turns = [await started(memory, f"t{number}") for number in range(2)]

    checks = [await started(memory, f"t{number}", 6144) for number in range(2)]

    for holder in (*checks, *turns):
        await holder.remove()
    whole = await started(memory, "t3", 2 * LIMIT)
    await whole.remove()


async def test_a_dropped_wait_ends_cancelled_holding_nothing_and_lets_the_next_through() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
    first = await started(memory, "t1", 2048)
    dropped = await waiting(memory, "t2")
    other = asyncio.create_task(enter(memory.hold("b", "s", "t3", _mb(2048), as_pod("ahead"))))
    await eventually(lambda: memory.find_waits("b", "s") != ())

    memory.drop("a", "s")

    assert dropped.task is not None
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(dropped.task, 5)
    assert memory.find_waits("a", "s") == ()
    await eventually(lambda: memory.find_waits("b", "s") == ())
    other.cancel()
    with pytest.raises(asyncio.CancelledError):
        await other
    await first.remove()
    whole = await started(memory, "t4")
    await whole.remove()


async def test_dropping_a_workspace_ends_every_wait_of_its_members() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
    first = await started(memory, "t1")
    waits = [
        asyncio.create_task(enter(memory.hold("a", member, "t2", _mb(LIMIT), as_pod("ahead"))))
        for member in ("s", "u")
    ]
    await eventually(lambda: memory.find_waits("a", "u") != ())

    memory.drop("a")
    memory.drop("b")

    for wait in waits:
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(wait, 5)
    await first.remove()


async def test_a_dropped_wait_cancelled_before_it_resumes_gives_back_nothing() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
    first = await started(memory, "t1")
    dropped = await waiting(memory, "t2")
    assert dropped.task is not None

    memory.drop("a", "s")
    dropped.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await dropped.task

    later = await waiting(memory, "t3")
    await first.remove()
    await asyncio.wait_for(later.started.wait(), 5)
    await later.remove()


async def test_a_task_whose_turn_was_removed_borrows_nothing_and_waits_behind_others() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
    turn = await started(memory, "t1")
    await turn.remove()
    other = await started(memory, "t2")

    later = await waiting(memory, "t1")

    assert memory.find_waits("a", "s") == (wait_of("t1", 0),)
    assert not later.started.is_set()
    await other.remove()
    await asyncio.wait_for(later.started.wait(), 5)
    await later.remove()


async def test_a_coder_waiting_after_a_scenario_writer_starts_first_and_the_writer_next() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
    first, second = await started(memory, "t1"), await started(memory, "t2")
    writer = await waiting(memory, "w", rank="behind")
    coder = await waiting(memory, "c")

    await first.remove()

    await asyncio.wait_for(coder.started.wait(), 5)
    assert not writer.started.is_set()
    assert memory.find_waits("a", "s") == (wait_of("w", 0),)
    await second.remove()
    await asyncio.wait_for(writer.started.wait(), 5)
    await coder.remove()
    await writer.remove()


async def test_a_running_scenario_writer_isnt_stopped_when_a_coder_starts_waiting() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
    writer = await started(memory, "w", rank="behind")
    other = await started(memory, "t1")
    coder = await waiting(memory, "c")

    assert writer.task is not None
    assert not writer.task.done()
    await writer.remove()
    await asyncio.wait_for(coder.started.wait(), 5)
    await other.remove()
    await coder.remove()


async def test_a_scenario_writer_waits_behind_a_coder_even_when_it_would_fit() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
    first = await started(memory, "t1")
    coder = await waiting(memory, "c", 8192)

    writer = await waiting(memory, "w", rank="behind")

    assert memory.find_waits("a", "s") == (wait_of("c", 4096, 8192), wait_of("w", 4096))
    await cancelled(coder)
    await asyncio.wait_for(writer.started.wait(), 5)
    await first.remove()
    await writer.remove()


async def test_a_behind_container_whose_asker_holds_memory_passes_coders_waiting() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
    writer = await started(memory, "w", rank="behind")
    other = await started(memory, "t1")
    coder = await waiting(memory, "c")

    check = await started(memory, "w", rank="behind")

    assert not coder.started.is_set()
    await check.remove()
    await writer.remove()
    await asyncio.wait_for(coder.started.wait(), 5)
    await other.remove()
    await coder.remove()


async def test_a_waiting_scenario_writer_cancelled_leaves_the_line_holding_nothing() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity().find)
    first, second = await started(memory, "t1"), await started(memory, "t2")
    writer = await waiting(memory, "w", rank="behind")

    await cancelled(writer)

    assert memory.find_waits("a", "s") == ()
    await first.remove()
    await second.remove()
    whole = await started(memory, "t3", 8192)
    await whole.remove()


async def test_a_last_hold_asked_first_passes_after_a_behind_and_an_ahead_one_asked_later() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
    held = await started(memory, "t1")
    last = await waiting(memory, "r", rank="last")
    writer = await waiting(memory, "w", rank="behind")
    coder = await waiting(memory, "c")

    await held.remove()
    await asyncio.wait_for(coder.started.wait(), 5)
    assert memory.find_waits("a", "s") == (wait_of("r", 0), wait_of("w", 0))
    await coder.remove()
    await asyncio.wait_for(writer.started.wait(), 5)
    assert memory.find_waits("a", "s") == (wait_of("r", 0),)
    await writer.remove()
    await asyncio.wait_for(last.started.wait(), 5)
    await last.remove()


async def test_a_running_last_container_isnt_stopped_when_a_coder_starts_waiting() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
    last = await started(memory, "r", rank="last")
    coder = await waiting(memory, "c")

    assert last.task is not None
    assert not last.task.done()
    await last.remove()
    await asyncio.wait_for(coder.started.wait(), 5)
    await coder.remove()


async def test_a_waiting_last_container_cancelled_leaves_the_line_holding_nothing() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
    first = await started(memory, "t1")
    last = await waiting(memory, "r", rank="last")

    await cancelled(last)

    assert memory.find_waits("a", "s") == ()
    await first.remove()
    whole = await started(memory, "t2")
    await whole.remove()


async def test_dropping_a_member_ends_the_waits_of_both_ranks() -> None:
    memory = ContainerMemory(TODAYS_GATE, FakeCapacity(LIMIT).find)
    first = await started(memory, "t1")
    writer = await waiting(memory, "w", rank="behind")
    coder = await waiting(memory, "c")

    memory.drop("a", "s")

    for dropped in (writer, coder):
        assert dropped.task is not None
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(dropped.task, 5)
    assert memory.find_waits("a", "s") == ()
    await first.remove()
