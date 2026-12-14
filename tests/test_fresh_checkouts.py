"""A fresh checkout: one left by an earlier orbit under its name dropped before it's made, and
none dropped when there's none left."""

from orbit.agent.application.fresh_checkouts import make_fresh_checkout
from tests.habitat_fakes import CHECKOUTS, FakeCheckouts


async def test_a_checkout_left_under_the_name_is_dropped_before_the_make() -> None:
    fake = FakeCheckouts()
    fake.left["run-1"] = "/old/run-1"

    path = await make_fresh_checkout(fake, "w1", "abc", "run-1")

    assert path == f"{CHECKOUTS}/w1/run-1"
    assert fake.calls == [("drop", "/old/run-1"), ("make", path)]
    assert fake.made == [(path, "abc")]


async def test_nothing_is_dropped_when_no_checkout_is_left_under_the_name() -> None:
    fake = FakeCheckouts()

    path = await make_fresh_checkout(fake, "w1", "abc", "run-1")

    assert fake.calls == [("make", path)]
    assert fake.dropped == []
