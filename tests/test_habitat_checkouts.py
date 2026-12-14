"""The habitat checkouts the builder and its proposals share: names numbered from one count
across their kinds, a checkout left by an earlier orbit dropped before one is made under its
name, each dropped as its work ends, and a failed drop recorded on the span current rather than
raised."""

from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.tracing import SpanEventName, use_span
from tests.habitat_fakes import CHECKOUTS, EventSpan, FakeCheckouts


async def test_checkouts_of_every_kind_are_numbered_from_one_count() -> None:
    checkouts = NumberedCheckouts(FakeCheckouts(), "w1")

    async with (
        checkouts.enter("abc", "build") as build,
        checkouts.enter("abc", "proposal") as proposal,
        checkouts.enter("abc", "proof") as proof,
    ):
        made = [build, proposal, proof]

    assert made == [
        f"{CHECKOUTS}/w1/build-1",
        f"{CHECKOUTS}/w1/proposal-2",
        f"{CHECKOUTS}/w1/proof-3",
    ]


async def test_a_checkout_left_under_the_name_is_dropped_before_one_is_made() -> None:
    fake = FakeCheckouts()
    fake.left["proposal-1"] = "/old/proposal-1"
    checkouts = NumberedCheckouts(fake, "w1")

    async with checkouts.enter("abc", "proposal") as path:
        assert fake.calls == [("drop", "/old/proposal-1"), ("make", path)]

    assert fake.calls == [("drop", "/old/proposal-1"), ("make", path), ("drop", path)]


async def test_a_checkout_that_wont_drop_is_recorded_on_the_span_not_raised() -> None:
    fake = FakeCheckouts(drop_failure="rm: busy")
    checkouts = NumberedCheckouts(fake, "w1")

    with use_span(EventSpan("build")) as span:
        async with checkouts.enter("abc", "build"):
            pass

    assert fake.dropped == [f"{CHECKOUTS}/w1/build-1"]
    assert span.events == [(SpanEventName.HABITAT_CLEANUP_FAILED, {"error": "rm: busy"})]


def test_each_name_given_is_numbered_from_the_same_count_as_the_checkouts() -> None:
    checkouts = NumberedCheckouts(FakeCheckouts(), "w1")

    names = [checkouts.number("snapshot"), checkouts.number("workroom")]

    assert names == ["snapshot-1", "workroom-2"]
