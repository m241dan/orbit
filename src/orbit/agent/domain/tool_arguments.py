import math
from collections.abc import Mapping
from typing import Any


def read_text(arguments: Mapping[str, Any], name: str) -> str:
    return str(arguments.get(name, ""))


def read_words(arguments: Mapping[str, Any], name: str) -> str:
    return " ".join(read_text(arguments, name).split())


def read_optional_text(arguments: Mapping[str, Any], name: str) -> str | None:
    value = arguments.get(name)
    return None if value is None else str(value)


def read_string(arguments: Mapping[str, Any], name: str) -> str | None:
    value = arguments.get(name)
    return value if isinstance(value, str) else None


def read_integer(arguments: Mapping[str, Any], name: str) -> int | None:
    """The whole number of argument ``name``, or none when it isn't one; a bool isn't."""
    value = arguments.get(name)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def read_number(arguments: Mapping[str, Any], name: str, default: float) -> float:
    """The number of argument ``name``, ``default`` when it's left out, or NaN when it isn't a
    number; a bool isn't."""
    value = arguments.get(name)
    if value is None:
        return default
    is_number = isinstance(value, int | float) and not isinstance(value, bool)
    return float(value) if is_number else math.nan


def read_strings(arguments: Mapping[str, Any], name: str) -> tuple[str, ...]:
    """The strings of argument ``name``, or none when it isn't a list of strings."""
    value = arguments.get(name)
    if not isinstance(value, list | tuple):
        return ()
    words = tuple(word for word in value if isinstance(word, str))
    return words if len(words) == len(value) else ()


def read_optional_strings(arguments: Mapping[str, Any], name: str) -> tuple[str, ...] | None:
    """The strings of argument ``name`` as :func:`read_strings` reads them, or ``None`` when it's
    left out."""
    return None if arguments.get(name) is None else read_strings(arguments, name)


def read_object(arguments: Mapping[str, Any], name: str) -> Mapping[str, Any] | None:
    value = arguments.get(name)
    return value if isinstance(value, Mapping) else None
