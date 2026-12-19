"""The keys a ``registries.conf.d`` drop-in holds, for checking that nothing but registries'
locations, their mirrors' locations and ``blocked`` reaches it."""

import tomllib
from collections.abc import Iterator, Mapping

ALLOWED_KEYS = frozenset(
    {
        "registry",
        "registry.location",
        "registry.mirror",
        "registry.mirror.location",
        "registry.blocked",
    }
)
"""Every key the runner's drop-in may hold, dotted by table."""


def find_drop_in_keys(text: str) -> set[str]:
    """Every key the TOML ``text`` holds, at any depth, its tables' names joined by dots, the
    entries of an array of tables sharing their table's name."""
    return set(_walk_keys(tomllib.loads(text), ""))


def _walk_keys(table: Mapping[str, object], prefix: str) -> Iterator[str]:
    """The dotted keys of ``table`` and of the tables it holds, each after ``prefix``."""
    for key, value in table.items():
        name = f"{prefix}{key}"
        yield name
        if isinstance(value, list):
            for entry in value:
                yield from _walk_keys(entry, f"{name}.")
