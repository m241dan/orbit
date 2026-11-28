"""The built-in roles, described by the ``roles.toml`` shipped with orbit in ``instructions/``
and told the Markdown files beside it that it names, and the texts of the planner's depths in the
Markdown files beside them."""

from collections.abc import Mapping
from importlib.resources import files
from importlib.resources.abc import Traversable

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.roles import Role, built_in_roles, load_built_in_roles
from orbit.agent.external.toml_files import read_toml
from orbit.protocol import PlannerDepth

ROLE_DIRECTORY = files(__package__) / "instructions"
"""The built-in roles' directory in the package: their ``roles.toml`` and Markdown files."""

DEPTH_FILES: Mapping[PlannerDepth, str] = {
    "technical": "planner-technical.md",
    "behaviour": "planner-behaviour.md",
    "product": "planner-product.md",
    "auto": "planner-auto.md",
    "autonomous": "planner-autonomous.md",
}
"""The Markdown file each of the planner's depths is in, in :data:`ROLE_DIRECTORY`, by depth."""


def read_built_in_roles(directory: Traversable = ROLE_DIRECTORY) -> dict[str, Role]:
    """The built-in roles ``directory``'s ``roles.toml`` describes, each told the text of the
    Markdown file there that it names.

    Raises :class:`ConfigError`, naming the file, if ``roles.toml`` or a Markdown file it names
    can't be read or is invalid.
    """
    roles = read_toml(directory / "roles.toml", load_built_in_roles)
    return built_in_roles(
        roles, {name: _read_text(directory / role.instructions) for name, role in roles.items()}
    )


def read_instruction_files(directory: Traversable = ROLE_DIRECTORY) -> dict[str, str]:
    """The Markdown file each built-in role's instructions are in, by role, as ``directory``'s
    ``roles.toml`` names it.

    Raises :class:`ConfigError`, naming the file, if ``roles.toml`` can't be read or is invalid.
    """
    roles = read_toml(directory / "roles.toml", load_built_in_roles)
    return {name: role.instructions for name, role in roles.items()}


def read_planner_depths(directory: Traversable = ROLE_DIRECTORY) -> dict[PlannerDepth, str]:
    """The text the planner is told for each of its depths, by depth: that of the depth's file
    of :data:`DEPTH_FILES` in ``directory``.

    Raises :class:`ConfigError`, naming the file, if one can't be read.
    """
    return {depth: _read_text(directory / file) for depth, file in DEPTH_FILES.items()}


def _read_text(path: Traversable) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from None
