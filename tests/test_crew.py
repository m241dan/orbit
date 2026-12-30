import asyncio

from orbit.execution.crew import Crew


class Member:
    """Work that, once started, waits for ``gate``, then raises ``error`` when given one; it
    records whether it ran and whether it was stopped."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.gate = asyncio.Event()
        self.ran = False
        self.ended = False

    async def __call__(self) -> None:
        self.ran = True
        try:
            await self.gate.wait()
        finally:
            self.ended = True
        if self.error is not None:
            raise self.error


async def settle() -> None:
    """Let the tasks ready to run, and their done callbacks, run."""
    for _ in range(3):
        await asyncio.sleep(0)


def record_failures() -> list[BaseException]:
    failures: list[BaseException] = []
    asyncio.get_running_loop().set_exception_handler(
        lambda loop, context: failures.append(context["exception"])
    )
    return failures


async def test_a_started_member_runs_and_is_counted() -> None:
    crew = Crew()
    member = Member()

    crew.start(member())
    await settle()

    assert member.ran and len(crew) == 1
    await crew.close()


async def test_a_finished_member_is_dropped() -> None:
    crew = Crew()
    member = Member()
    crew.start(member())
    await settle()

    member.gate.set()
    await settle()

    assert len(crew) == 0
    await crew.close()


async def test_a_members_failure_ends_only_itself_and_is_reported() -> None:
    failures = record_failures()
    crew = Crew()
    error = OSError("broken")
    failing, other = Member(error=error), Member()
    crew.start(failing())
    crew.start(other())
    await settle()

    failing.gate.set()
    await settle()

    assert failing.ended and not other.ended and len(crew) == 1
    assert failures == [error]
    await crew.close()


async def test_close_stops_and_awaits_every_member_reporting_nothing() -> None:
    failures = record_failures()
    crew = Crew()
    first, second = Member(), Member()
    crew.start(first())
    crew.start(second())
    await settle()

    await crew.close()

    assert first.ended and second.ended and len(crew) == 0 and failures == []


async def test_a_tracked_tasks_failure_ends_only_itself_and_is_left_to_its_runner() -> None:
    failures = record_failures()
    crew = Crew()
    other = Member()
    crew.start(other())

    async def tracked() -> None:
        crew.track()
        raise OSError("broken")

    task = asyncio.create_task(tracked())
    await asyncio.wait({task})
    await settle()

    assert isinstance(task.exception(), OSError) and not other.ended and len(crew) == 1
    assert failures == []
    await crew.close()


async def test_a_tracked_task_is_owned_till_it_ends() -> None:
    crew = Crew()
    gate = asyncio.Event()

    async def tracked() -> None:
        crew.track()
        await gate.wait()

    task = asyncio.create_task(tracked())
    await settle()
    assert len(crew) == 1

    gate.set()
    await task
    await settle()

    assert len(crew) == 0
    await crew.close()


async def test_close_stops_a_tracked_task() -> None:
    crew = Crew()

    async def tracked() -> None:
        crew.track()
        await asyncio.Event().wait()

    task = asyncio.create_task(tracked())
    await settle()

    await crew.close()

    assert task.cancelled()


async def test_a_member_tracked_during_close_is_stopped_and_awaited() -> None:
    crew = Crew()
    late_ended = asyncio.Event()

    async def late() -> None:
        crew.track()
        try:
            await asyncio.Event().wait()
        finally:
            late_ended.set()

    lates: list[asyncio.Task[None]] = []

    async def first() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            lates.append(asyncio.create_task(late()))
            await settle()

    crew.start(first())
    await settle()

    await crew.close()

    assert late_ended.is_set() and len(crew) == 0


async def test_a_member_started_after_close_never_runs() -> None:
    crew = Crew()
    await crew.close()
    member = Member()

    crew.start(member())
    await settle()

    assert not member.ran and len(crew) == 0


async def test_close_cancelled_meanwhile_still_stops_its_members_and_is_cancelled() -> None:
    crew = Crew()
    member_ended = asyncio.Event()

    async def stubborn() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            member_ended.set()

    crew.start(stubborn())
    await settle()
    closing = asyncio.create_task(crew.close())
    await asyncio.sleep(0)

    closing.cancel()
    await asyncio.wait({closing})

    assert closing.cancelled() and member_ended.is_set()


async def test_close_ends_while_an_ended_members_done_callbacks_have_yet_to_run() -> None:
    crew = Crew()

    async def tracked() -> None:
        crew.track()

    task = asyncio.create_task(tracked())
    await asyncio.sleep(0)
    assert task.done() and len(crew) == 1

    await crew.close()

    assert len(crew) == 0


async def test_run_returns_its_works_result() -> None:
    crew = Crew()

    async def work() -> int:
        return 42

    assert await crew.run(work()) == 42
    await settle()
    assert len(crew) == 0


async def test_run_raises_its_works_error_reporting_nothing() -> None:
    failures = record_failures()
    crew = Crew()
    error = OSError("broken")
    member = Member(error=error)
    member.gate.set()

    try:
        await crew.run(member())
    except OSError as raised:
        assert raised is error
    else:
        raise AssertionError("run raised nothing")
    await settle()
    assert failures == []


async def test_close_cancels_work_being_run() -> None:
    crew = Crew()
    member = Member()
    running = asyncio.create_task(crew.run(member()))
    await settle()

    await crew.close()
    await asyncio.wait({running})

    assert member.ended and running.cancelled()


async def test_run_after_close_is_cancelled_before_the_work_runs() -> None:
    crew = Crew()
    await crew.close()
    member = Member()

    running = asyncio.create_task(crew.run(member()))
    await asyncio.wait({running})

    assert running.cancelled() and not member.ran


async def test_stop_ends_every_member_and_leaves_the_crew_open_to_new_ones() -> None:
    crew = Crew()
    stopped, later = Member(), Member()
    crew.start(stopped())
    await settle()

    await crew.stop()
    crew.start(later())
    await settle()

    assert stopped.ended and later.ran and not later.ended and len(crew) == 1
    await crew.close()
