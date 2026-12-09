"""Which names a server certificate holds: those it's made for once, then the local names it
lacks; and which ``orbit certs server --keep`` reissues it for: those it holds, then the names
given it lacks, or none when it holds them all."""

import pytest

from orbit.agent.domain.certificate_names import list_server_names, merge_names

HELD = ("box", "localhost", "127.0.0.1")


@pytest.mark.parametrize(
    ("names", "held"),
    [
        (("box",), ("box", "localhost", "127.0.0.1")),
        (("box", "10.0.0.5"), ("box", "10.0.0.5", "localhost", "127.0.0.1")),
        (("box", "box", "orbit", "box"), ("box", "orbit", "localhost", "127.0.0.1")),
        ((), ("localhost", "127.0.0.1")),
    ],
)
def test_a_server_certificate_holds_its_names_once_in_order_then_the_local_names(
    names: tuple[str, ...], held: tuple[str, ...]
) -> None:
    assert list_server_names(names) == held


@pytest.mark.parametrize(
    ("names", "held"),
    [
        (("127.0.0.1", "box", "localhost"), ("127.0.0.1", "box", "localhost")),
        (("localhost", "box"), ("localhost", "box", "127.0.0.1")),
        (("box", "127.0.0.1"), ("box", "127.0.0.1", "localhost")),
    ],
)
def test_a_local_name_among_the_names_keeps_its_place_and_is_not_added_again(
    names: tuple[str, ...], held: tuple[str, ...]
) -> None:
    assert list_server_names(names) == held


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
