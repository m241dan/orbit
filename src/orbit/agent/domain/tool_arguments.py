"""The arguments of an agent's call to one of orbit's tools, read as the values they give."""

from collections.abc import Mapping
from typing import Any


def read_text(arguments: Mapping[str, Any], name: str) -> str:
    """The text ``arguments`` give as ``name``, written out if it isn't a string; empty when
    they give none."""
    return str(arguments.get(name, ""))
