from collections.abc import Mapping
from typing import Any, Final

from pydantic import TypeAdapter, ValidationError

INVALID_CONFIG = "Invalid orbit configuration: "


KEY_PROBLEM = "[key]"


PLANNER_SETS_UP: Final = "set up verification with the planner."

PROOF_CHECKS: Final = (
    "the habitat's proof runs the setup and the task checks now; delete this trigger from your"
    " config.toml."
)

TASK_CHECKS_RUN: Final = (
    "every task runs the task checks, and the habitat's proof runs them when the habitat is"
    " built; delete this trigger from your config.toml."
)

REMOVED_TABLES: Mapping[tuple[str, str], str] = {
    ("roles", "configurator"): PLANNER_SETS_UP,
    ("triggers", "configure-checks"): PLANNER_SETS_UP,
    ("triggers", "set-up-verification"): PLANNER_SETS_UP,
    ("triggers", "startup-check"): PROOF_CHECKS,
    ("triggers", "startup-fix"): PROOF_CHECKS,
}


class ConfigError(ValueError):
    pass


def removal_error(key: str, instead: str = PLANNER_SETS_UP) -> str:
    return f"{key} was removed: {instead}"


def refuse_removed_tables(data: Mapping[str, object]) -> None:
    """Raise :class:`ConfigError` naming each of :data:`REMOVED_TABLES` that ``data`` sets."""
    removed = [
        removal_error(f"{table}.{name}", instead)
        for (table, name), instead in REMOVED_TABLES.items()
        if _sets_table(data.get(table), name)
    ]
    if removed:
        raise ConfigError("\n".join(removed))


def _sets_table(tables: object, name: str) -> bool:
    return isinstance(tables, Mapping) and name in tables


def load_section[T](data: Mapping[str, Any], name: str, kind: type[T]) -> T:
    """The section ``name`` of ``data``, as a ``kind`` over its defaults.

    Raises :class:`ConfigError` naming each key that's invalid, as ``section.key``.
    """
    try:
        return TypeAdapter(kind).validate_python(data.get(name, {}))
    except ValidationError as exc:
        raise ConfigError(validation_problems(exc, (name,))) from None


def validation_problems(error: ValidationError, section: tuple[str, ...] = ()) -> str:
    problems = []
    for problem in error.errors():
        if problem["type"] == "default_factory_not_called":
            continue
        problems.append(f"{dotted(section + problem['loc'])}: {problem['msg']}")
    return "\n".join(problems)


def dotted(loc: tuple[int | str, ...]) -> str:
    parts = loc[:-1] if loc[-1:] == (KEY_PROBLEM,) else loc
    return ".".join(str(part + 1) if isinstance(part, int) else part for part in parts)
