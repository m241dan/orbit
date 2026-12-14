"""The habitat checkouts the builder and its proposals share: names numbered from one count
across their kinds, a checkout left by an earlier orbit dropped before one is made under its
name, and a failed drop recorded on the span current rather than raised."""

from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.tracing import SpanEventName, use_span
from tests.habitat_fakes import CHECKOUTS, EventSpan, FakeCheckouts


async def test_checkouts_of_every_kind_are_numbered_from_one_count() -> None:
    checkouts = NumberedCheckouts(FakeCheckouts(), "w1")

    made = [
        await checkouts.make("abc", "build"),
        await checkouts.make("abc", "proposal"),
        await checkouts.make("abc", "proof"),
    ]

    assert made == [
        f"{CHECKOUTS}/w1/build-1",
        f"{CHECKOUTS}/w1/proposal-2",
        f"{CHECKOUTS}/w1/proof-3",
    ]


async def test_a_checkout_left_under_the_name_is_dropped_before_one_is_made() -> None:
    fake = FakeCheckouts()
    fake.left["proposal-1"] = "/old/proposal-1"
    checkouts = NumberedCheckouts(fake, "w1")

    path = await checkouts.make("abc", "proposal")

    assert fake.calls == [("drop", "/old/proposal-1"), ("make", path)]


async def test_a_checkout_that_wont_drop_is_recorded_on_the_span_not_raised() -> None:
    fake = FakeCheckouts(drop_failure="rm: busy")
    checkouts = NumberedCheckouts(fake, "w1")

    with use_span(EventSpan("build")) as span:
        await checkouts.drop("/state/checkouts/w1/build-1")

    assert fake.dropped == ["/state/checkouts/w1/build-1"]
    assert span.events == [(SpanEventName.HABITAT_CLEANUP_FAILED, {"error": "rm: busy"})]
