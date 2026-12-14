"""A fresh checkout: one left by an earlier orbit under its name dropped before it's made, and
none dropped when there's none left; entered for a piece of work, dropped however the work ends,
cancellation included, a failed drop recorded on the span current, never replacing how the work
came out."""

import asyncio

import pytest

from orbit.agent.application.fresh_checkouts import enter_fresh_checkout, make_fresh_checkout
from orbit.tracing import SpanEventName, use_span
from tests.habitat_fakes import CHECKOUTS, EventSpan, FakeCheckouts

PATH = f"{CHECKOUTS}/w1/run-1"


class GatedCheckouts(FakeCheckouts):
    """Checkouts whose drops each wait for :attr:`gate`, having set :attr:`dropping`."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.dropping = asyncio.Event()

    async def drop(self, path: str) -> None:
        self.dropping.set()
        await self.gate.wait()
        await super().drop(path)


async def test_a_checkout_left_under_the_name_is_dropped_before_the_make() -> None:
    fake = FakeCheckouts()
    fake.left["run-1"] = "/old/run-1"

    path = await make_fresh_checkout(fake, "w1", "abc", "run-1")

    assert path == PATH
    assert fake.calls == [("drop", "/old/run-1"), ("make", path)]
    assert fake.made == [(path, "abc")]


async def test_nothing_is_dropped_when_no_checkout_is_left_under_the_name() -> None:
    fake = FakeCheckouts()

    path = await make_fresh_checkout(fake, "w1", "abc", "run-1")

    assert fake.calls == [("make", path)]
    assert fake.dropped == []


async def test_an_entered_checkout_is_made_fresh_and_dropped_as_the_body_ends() -> None:
    fake = FakeCheckouts()
    fake.left["run-1"] = "/old/run-1"

    async with enter_fresh_checkout(fake, "w1", "abc", "run-1") as path:
        assert fake.calls == [("drop", "/old/run-1"), ("make", PATH)]

    assert path == PATH
    assert fake.calls == [("drop", "/old/run-1"), ("make", PATH), ("drop", PATH)]


async def test_an_entered_checkout_is_dropped_when_the_body_raises() -> None:
    fake = FakeCheckouts()

    with pytest.raises(ValueError, match="broke"):
        async with enter_fresh_checkout(fake, "w1", "abc", "run-1"):
            raise ValueError("broke")

    assert fake.dropped == [PATH]


async def test_an_entered_checkout_is_dropped_to_the_end_when_the_body_is_cancelled() -> None:
    fake = GatedCheckouts()
    entered = asyncio.Event()

    async def work() -> None:
        async with enter_fresh_checkout(fake, "w1", "abc", "run-1"):
            entered.set()
            await asyncio.Event().wait()

    running = asyncio.create_task(work())
    await asyncio.wait_for(entered.wait(), 5)
    running.cancel()
    await asyncio.wait_for(fake.dropping.wait(), 5)
    running.cancel()  # A second cancellation, mid-drop, doesn't stop the drop either.
    fake.gate.set()

    with pytest.raises(asyncio.CancelledError):
        await running
    assert fake.dropped == [PATH]


async def test_a_failed_drop_is_recorded_and_the_bodys_result_stands() -> None:
    fake = FakeCheckouts(drop_failure="rm: busy")

    async def work() -> str:
        async with enter_fresh_checkout(fake, "w1", "abc", "run-1"):
            return "done"

    with use_span(EventSpan("run")) as span:
        done = await work()

    assert done == "done"
    assert fake.dropped == [PATH]
    assert span.events == [(SpanEventName.HABITAT_CLEANUP_FAILED, {"error": "rm: busy"})]


async def test_a_failed_drop_is_recorded_and_the_bodys_exception_stands() -> None:
    fake = FakeCheckouts(drop_failure="rm: busy")

    with use_span(EventSpan("run")) as span, pytest.raises(ValueError, match="broke"):
        async with enter_fresh_checkout(fake, "w1", "abc", "run-1"):
            raise ValueError("broke")

    assert span.events == [(SpanEventName.HABITAT_CLEANUP_FAILED, {"error": "rm: busy"})]
