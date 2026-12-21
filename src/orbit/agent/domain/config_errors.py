"""The error a project file raises when it's invalid, and the readable description of what's
wrong with it."""

from collections.abc import Mapping
from typing import Any, Final

from pydantic import TypeAdapter, ValidationError

INVALID_CONFIG = "Invalid orbit configuration: "
"""What the message about an invalid configuration starts with."""


KEY_PROBLEM = "[key]"
"""What pydantic puts after a table's key in the location of a problem with the key itself."""


PLANNER_SETS_UP: Final = "set up verification with the planner."
"""What a config naming something that setting up verification with the planner replaced is
told to do instead."""

PROOF_CHECKS: Final = (
    "the habitat's proof runs the setup and the task checks now; delete this trigger from your"
    " config.toml."
)
"""What a config naming a trigger or an event of the startup check, which the habitat's proof
replaced, is told to do instead."""

TASK_CHECKS_RUN: Final = (
    "every task runs the task checks, and the habitat's proof runs them when the habitat is"
    " built; delete this trigger from your config.toml."
)
"""What a config whose trigger names the task checks as its ``checks``, which ran nothing once
the habitat's proof replaced the startup check, is told instead."""

REMOVED_TABLES: Mapping[tuple[str, str], str] = {
    ("roles", "configurator"): PLANNER_SETS_UP,
    ("triggers", "configure-checks"): PLANNER_SETS_UP,
    ("triggers", "set-up-verification"): PLANNER_SETS_UP,
    ("triggers", "startup-check"): PROOF_CHECKS,
    ("triggers", "startup-fix"): PROOF_CHECKS,
}
"""The tables orbit no longer takes, each by its top-level table and its name, with what a
config setting it is told to do instead: setting up verification with the planner replaced the
configurator and its triggers, and the habitat's proof the startup check and its fix."""


class ConfigError(ValueError):
    """The configuration is invalid; the message says where and why, on one line per problem."""


def removal_error(key: str, instead: str = PLANNER_SETS_UP) -> str:
    """The config error for ``key``, a name orbit no longer takes, saying what to do
    ``instead``: by default, set up verification with the planner, which replaced it."""
    return f"{key} was removed: {instead}"


def refuse_removed_tables(data: Mapping[str, object]) -> None:
    """Raise :class:`ConfigError` naming each table of :data:`REMOVED_TABLES` that ``data``, a
    config file's contents, sets, on a line of its own, as :func:`removal_error` says, if it
    sets one."""
    removed = [
        removal_error(f"{table}.{name}", instead)
        for (table, name), instead in REMOVED_TABLES.items()
        if _sets_table(data.get(table), name)
    ]
    if removed:
        raise ConfigError("\n".join(removed))


def _sets_table(tables: object, name: str) -> bool:
    """Whether ``tables``, a top-level table of a config file, if it is one, has ``name``."""
    return isinstance(tables, Mapping) and name in tables


def load_section[T](data: Mapping[str, Any], name: str, kind: type[T]) -> T:
    """The section ``name`` of ``data``, a config file's contents, as a ``kind``, over its
    defaults: what ``kind`` makes of an empty table, without the section. Its other tables are
    ignored.

    Raises :class:`ConfigError` naming each key that's invalid, as ``section.key``.
    """
    try:
        return TypeAdapter(kind).validate_python(data.get(name, {}))
    except ValidationError as exc:
        raise ConfigError(validation_problems(exc, (name,))) from None


def validation_problems(error: ValidationError, section: tuple[str, ...] = ()) -> str:
    """``error``'s problems, one per line, each saying where, under ``section`` if it's given,
    and why. A default left unworked out because another field is invalid isn't a problem of
    its own."""
    problems = []
    for problem in error.errors():
        if problem["type"] == "default_factory_not_called":
            continue
        problems.append(f"{dotted(section + problem['loc'])}: {problem['msg']}")
    return "\n".join(problems)


def dotted(loc: tuple[int | str, ...]) -> str:
    """The dotted key of ``loc``, the location of a problem, such as ``roles.coder.model`` or
    ``skills.1.paths``, with list entries counted from 1; a problem with a table's key is at
    that key."""
    parts = loc[:-1] if loc[-1:] == (KEY_PROBLEM,) else loc
    return ".".join(str(part + 1) if isinstance(part, int) else part for part in parts)
