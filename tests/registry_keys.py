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
    return set(_walk_keys(tomllib.loads(text), ""))


def _walk_keys(table: Mapping[str, object], prefix: str) -> Iterator[str]:
    for key, value in table.items():
        name = f"{prefix}{key}"
        yield name
        if isinstance(value, list):
            for entry in value:
                yield from _walk_keys(entry, f"{name}.")
