"""Which names ``orbit certs server --keep`` reissues the server certificate for: those it holds,
then the names given it lacks, or none when it holds them all."""

import pytest

from orbit.agent.domain.certificate_names import merge_names

HELD = ("box", "localhost", "127.0.0.1")


@pytest.mark.parametrize(
    ("held", "given", "merged"),
    [
        (HELD, ("orbit",), ("box", "localhost", "127.0.0.1", "orbit")),
        (HELD, ("orbit", "10.0.0.5"), ("box", "localhost", "127.0.0.1", "orbit", "10.0.0.5")),
        (HELD, ("box", "orbit"), ("box", "localhost", "127.0.0.1", "orbit")),
        (HELD, ("orbit", "orbit"), ("box", "localhost", "127.0.0.1", "orbit")),
        ((), ("orbit",), ("orbit",)),
    ],
)
def test_the_held_names_come_first_then_each_given_one_they_lack_once(
    held: tuple[str, ...], given: tuple[str, ...], merged: tuple[str, ...]
) -> None:
    assert merge_names(held, given) == merged


@pytest.mark.parametrize(
    ("held", "given"),
    [
        (HELD, ("box",)),
        (HELD, ("127.0.0.1", "box")),
        (HELD, ()),
        ((), ()),
    ],
)
def test_nothing_is_reissued_when_every_given_name_is_held(
    held: tuple[str, ...], given: tuple[str, ...]
) -> None:
    assert merge_names(held, given) is None
