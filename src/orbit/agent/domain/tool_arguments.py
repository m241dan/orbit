"""The arguments of an agent's call to one of orbit's tools, read as the values they give."""

from collections.abc import Mapping
from typing import Any


def read_text(arguments: Mapping[str, Any], name: str) -> str:
    """The text ``arguments`` give as ``name``, written out if it isn't a string; empty when
    they give none."""
    return str(arguments.get(name, ""))


def read_words(arguments: Mapping[str, Any], name: str) -> str:
    """The text ``arguments`` give as ``name``, as :func:`read_text` reads it, on one line, its
    runs of whitespace collapsed to single spaces."""
    return " ".join(read_text(arguments, name).split())


def read_optional_text(arguments: Mapping[str, Any], name: str) -> str | None:
    """The text ``arguments`` give as ``name``, written out if it isn't a string; ``None`` when
    they give none, or give it as null."""
    value = arguments.get(name)
    return None if value is None else str(value)


def read_string(arguments: Mapping[str, Any], name: str) -> str | None:
    """The string ``arguments`` give as ``name``; ``None`` when they give none, or give
    something else.

    Unlike :func:`read_text`, a value that isn't a string isn't written out: what reads with
    this, such as a ``run_check`` step or a ``complete_task`` summary watched for check reuse,
    takes anything but a string to mean no value at all."""
    value = arguments.get(name)
    return value if isinstance(value, str) else None


def read_object(arguments: Mapping[str, Any], name: str) -> Mapping[str, Any] | None:
    """The object ``arguments`` give as ``name``; ``None`` when they give none, or give
    something else."""
    value = arguments.get(name)
    return value if isinstance(value, Mapping) else None
