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


def read_object(arguments: Mapping[str, Any], name: str) -> Mapping[str, Any] | None:
    value = arguments.get(name)
    return value if isinstance(value, Mapping) else None
