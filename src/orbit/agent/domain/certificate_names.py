from collections.abc import Iterable, Sequence

LOCAL_NAMES = ("localhost", "127.0.0.1")


def list_server_names(names: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys((*names, *LOCAL_NAMES)))


def merge_names(held: Sequence[str], given: Sequence[str]) -> tuple[str, ...] | None:
    missing = tuple(dict.fromkeys(name for name in given if name not in held))
    return (*held, *missing) if missing else None
