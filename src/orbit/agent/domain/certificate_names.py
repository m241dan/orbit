"""Which names a server certificate holds: those it's made for, then the local names, and, when
it keeps the names it holds (``orbit certs server --keep``), those it's reissued for."""

from collections.abc import Iterable, Sequence

LOCAL_NAMES = ("localhost", "127.0.0.1")
"""The names every server certificate holds, so frontends on its machine can reach it."""


def list_server_names(names: Iterable[str]) -> tuple[str, ...]:
    """The names a server certificate for ``names`` holds: each of them once, then
    ``localhost`` and ``127.0.0.1`` unless among them."""
    return tuple(dict.fromkeys((*names, *LOCAL_NAMES)))


def merge_names(held: Sequence[str], given: Sequence[str]) -> tuple[str, ...] | None:
    """The names a certificate holding ``held`` is reissued for to hold ``given`` too: ``held``
    in order, then each of ``given`` it lacks, once; nothing when it holds every one already."""
    missing = tuple(dict.fromkeys(name for name in given if name not in held))
    return (*held, *missing) if missing else None
