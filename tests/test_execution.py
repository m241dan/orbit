from collections.abc import Awaitable, Callable

from orbit.execution import ignore_awaited, ignore_change


def test_ignoring_a_change_does_nothing_and_returns_none() -> None:
    note: Callable[[], object] = ignore_change
    assert note() is None


def test_ignoring_a_change_accepts_any_arguments_and_returns_none() -> None:
    note_one: Callable[[str], object] = ignore_change
    note_two: Callable[[str, None], object] = ignore_change
    assert (note_one("row"), note_two("pair", None)) == (None, None)


async def test_ignoring_an_awaited_call_accepts_any_arguments_and_returns_none() -> None:
    wait_none: Callable[[], Awaitable[object]] = ignore_awaited
    wait_two: Callable[[str, None], Awaitable[object]] = ignore_awaited
    assert (await wait_none(), await wait_two("pair", None)) == (None, None)
