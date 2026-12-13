"""The variables of orbit's environment an agent's process inherits: those it may have, less
those it must not."""

from collections.abc import Collection, Mapping
from enum import Enum


class InheritedVariables(Enum):
    """A choice of every variable, where a collection would name some."""

    EVERY_VARIABLE = "every variable"


def inherit_variables(
    environ: Mapping[str, str],
    allowed: Collection[str] | InheritedVariables,
    dropped: Collection[str],
) -> dict[str, str]:
    """The variables of ``environ`` that ``allowed`` names, or all of them for
    ``EVERY_VARIABLE``, minus those in ``dropped``."""
    return {
        name: value
        for name, value in environ.items()
        if (allowed is InheritedVariables.EVERY_VARIABLE or name in allowed) and name not in dropped
    }
