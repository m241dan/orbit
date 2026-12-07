"""Which names a server certificate is reissued for when it keeps the names it holds: ``orbit
certs server --keep``."""

from collections.abc import Sequence


def merge_names(held: Sequence[str], given: Sequence[str]) -> tuple[str, ...] | None:
    """The names a certificate holding ``held`` is reissued for to hold ``given`` too: ``held``
    in order, then each of ``given`` it lacks, once; nothing when it holds every one already."""
    missing = tuple(dict.fromkeys(name for name in given if name not in held))
    return (*held, *missing) if missing else None
