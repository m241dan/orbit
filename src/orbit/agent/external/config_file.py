"""Orbit's project configuration file, ``.orbit/config.toml``."""

from collections.abc import Iterable
from dataclasses import replace
from importlib.resources import files
from pathlib import Path
from typing import Any

from orbit.agent.application.ports import ChecksUnreadable, ConfigWriteFailed
from orbit.agent.domain.checks import CONFIG_PATH as CONFIG_PATH
from orbit.agent.domain.checks import ChecksProposal, ConfiguredChecks
from orbit.agent.domain.config import LayeredConfig, OrbitConfig, Package, load_layered
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.config_report import ConfigSources, Written
from orbit.agent.domain.config_update import reference_with_checks, with_checks
from orbit.agent.domain.layers import Layer, SharedRuntimeError, UserConfigError, with_runtime
from orbit.agent.domain.mapped_paths import list_mapped_paths
from orbit.agent.domain.skills import (
    SkillMapping,
    check_role_skills,
    check_skill_mappings,
    inside_project,
)
from orbit.agent.external.built_in_roles import read_built_in_roles, read_instruction_files
from orbit.agent.external.built_in_triggers import read_built_in_triggers, read_template_files
from orbit.agent.external.role_instructions import with_instructions, with_prompts
from orbit.agent.external.runtimes import read_runtime_rules
from orbit.agent.external.skill_files import read_skill_library
from orbit.agent.external.toml_files import read_toml
from orbit.agent.external.user_config import read_user_config, read_user_layer, read_user_roles
from orbit.agent.external.whole_files import write_whole

REFERENCE = files(__package__) / "reference" / "config.toml"
"""The reference config shipped with orbit, as
:func:`~orbit.agent.external.reference_config.reference_config` generates it."""


def read_config(root: str, config_dir: Path, runtime: str | None = None) -> OrbitConfig:
    """The configuration in ``root``'s file over the role fields and personal roles the user
    config in ``config_dir`` sets (see :func:`read_user_roles`) and the defaults, whose roles
    and triggers are the shipped ones (see
    :func:`~orbit.agent.external.built_in_triggers.read_built_in_triggers`); without a file, the
    defaults with the user config's roles. A role's instructions and a trigger's prompt naming a
    Markdown file are that file's text (see
    :func:`~orbit.agent.external.role_instructions.resolve_instructions`), taken from the file's
    directory. A run's ``runtime``, if given, is the runtime of every role that doesn't name
    its own (see :func:`~orbit.agent.domain.layers.with_runtime`). Each role's model is held to
    the models its runtime takes, and each enabled role to what its runtime can do, as
    :func:`~orbit.agent.external.runtimes.read_runtime_rules` reads them, and the configuration
    has those models, and the skills in effect in ``root`` (see
    :func:`~orbit.agent.external.skill_files.read_skill_library`).

    Raises :class:`ConfigError`, naming the file, if it, the user config, a role's instructions
    file or a trigger's prompt file can't be read or is invalid, as it is when a role's runtime
    doesn't take
    its model or a role asks for what its runtime can't do, a role names a skill that isn't in
    effect (see :func:`~orbit.agent.domain.skills.check_role_skills`), or a ``[[skills]]`` entry
    names a path that isn't a file or folder in ``root`` or a skill that isn't in effect (see
    :func:`~orbit.agent.domain.skills.check_skill_mappings`); it names the user config if the
    personal roles break a rule across the roles that the others keep or it set the skills a
    role names, and the skill's file or folder if a skill is invalid.
    """
    return _read_layered(root, config_dir, runtime).config


def read_checks(root: str, config_dir: Path, runtime: str | None = None) -> ConfiguredChecks:
    """The checks the configuration :func:`read_config` reads in ``root``, over the user config
    in ``config_dir`` with the run's ``runtime``, if any, sets: its task checks, named sets,
    setup and triggers, the built-in, the user config's and the project's.

    Raises :class:`ChecksUnreadable`, naming the file, if a file can't be read or is invalid,
    as :func:`read_config` says.
    """
    try:
        config = read_config(root, config_dir, runtime)
    except (ConfigError, OSError) as exc:
        raise ChecksUnreadable(str(exc)) from exc
    verification = config.verification
    return ConfiguredChecks(
        verification.task_checks, verification.check_sets, config.setup, config.triggers
    )


def read_config_sources(root: str, config_dir: Path) -> ConfigSources:
    """What the configuration in effect in ``root`` is resolved from: the configuration
    :func:`read_config` reads, with the layer each of its roles', triggers' and MCP servers'
    fields came from, ``root``'s file and the user config in ``config_dir`` as written, and the
    files the built-in roles' instructions and the shipped triggers' prompts are in.

    Raises :class:`ConfigError` as :func:`read_config` does.
    """
    layered = _read_layered(root, config_dir)
    path = Path(root) / CONFIG_PATH
    project = read_toml(path, dict) if path.exists() else {}
    return ConfigSources(
        layered.config,
        layered.role_layers,
        Written(Layer("project", str(path)), project),
        Written(read_user_layer(config_dir), read_user_config(config_dir, dict, {})),
        read_instruction_files(),
        layered.trigger_layers,
        read_template_files(),
        layered.server_layers,
    )


def _read_layered(root: str, config_dir: Path, runtime: str | None = None) -> LayeredConfig:
    """The configuration :func:`read_config` reads, with the run's ``runtime``, if given, with
    the layer each of its roles' fields came from.

    Raises :class:`ConfigError` as :func:`read_config` does.
    """
    layered = _read_files(root, config_dir, runtime)
    skills = read_skill_library(root)
    layered = replace(layered, config=layered.config.model_copy(update={"skill_library": skills}))
    _check_role_skills(root, layered)
    _check_skill_mappings(root, layered.config)
    return layered


def _check_role_skills(root: str, layered: LayeredConfig) -> None:
    """Raise :class:`ConfigError` if a role among ``layered``'s, built-in, personal or the
    project's, enabled or not, names a skill that isn't among its skills, role by role in order
    (see :func:`~orbit.agent.domain.skills.check_role_skills`), naming the file that set the
    role's skills: the user config or ``root``'s file, which stands in for the package and the
    defaults, as they have none."""
    config = layered.config
    for name, role in config.roles.items():
        try:
            check_role_skills(name, role.skills, config.skill_library)
        except ConfigError as exc:
            path = layered.role_layers[name]["skills"].path or Path(root) / CONFIG_PATH
            raise ConfigError(f"{path}: {exc}") from None


def _check_skill_mappings(root: str, config: OrbitConfig) -> None:
    """Raise :class:`ConfigError`, naming ``root``'s file, if ``config``'s ``[[skills]]`` entries
    name a path that's empty, holds a NUL byte, isn't relative, leaves the project, by its ``..``
    or its links, or isn't a file or folder in ``root``, or a skill that isn't among its skills
    (see :func:`~orbit.agent.domain.skills.check_skill_mappings`)."""
    paths = _looked_for(config.skills)
    present, escaping = _present(root, paths), _escaping(root, paths)
    try:
        check_skill_mappings(config.skills, config.skill_library, present, escaping)
    except ConfigError as exc:
        raise ConfigError(f"{Path(root) / CONFIG_PATH}: {exc}") from None


def _looked_for(mappings: Iterable[SkillMapping]) -> set[str]:
    """The paths the ``mappings`` name, as written, but those that are empty, hold a NUL byte,
    aren't relative or leave the project by their ``..``, which aren't looked for."""
    return {path for path in list_mapped_paths(mappings) if inside_project(path)}


def _present(root: str, paths: Iterable[str]) -> set[str]:
    """The ``paths`` that are files or folders in ``root``."""
    return {path for path in paths if _in_project(Path(root) / path)}


def _escaping(root: str, paths: Iterable[str]) -> set[str]:
    """The ``paths`` in ``root`` whose links, followed, lead out of it."""
    top = Path(root).resolve()
    return {path for path in paths if not (Path(root) / path).resolve().is_relative_to(top)}


def _in_project(path: Path) -> bool:
    """Whether ``path`` is a file or folder."""
    return path.is_file() or path.is_dir()


def _read_files(root: str, config_dir: Path, runtime: str | None) -> LayeredConfig:
    """The configuration :func:`_read_layered` reads but its skills, which no file sets.

    Raises :class:`ConfigError` as :func:`read_config` does for the files.
    """
    built_in = read_built_in_roles()
    package = Package(built_in, read_built_in_triggers())
    user = with_runtime(read_user_roles(config_dir, built_in), runtime)
    rules = read_runtime_rules(config_dir)
    path = Path(root) / CONFIG_PATH
    exists = path.exists()
    data = read_toml(path, lambda table: _with_texts(table, path.parent)) if exists else {}
    try:
        named = str(path) if exists else None
        return load_layered(data, package, user, named, rules)
    except SharedRuntimeError as exc:
        raise ConfigError(f"{user.layer.path}{_with_runtime(runtime)}: {exc}") from None
    except UserConfigError as exc:
        raise ConfigError(f"{user.layer.path}: {exc}") from None
    except ConfigError as exc:  # Errors the user config is at fault for are raised as above.
        raise ConfigError(f"{path}: {exc}") from None


def _with_texts(data: dict[str, Any], base: Path) -> dict[str, Any]:
    """``data``, the project file's contents, with its roles' instructions and its triggers'
    prompts that name Markdown files resolved from ``base``, its directory.

    Raises :class:`ConfigError`, naming the role or trigger and the file, if a file can't be
    read.
    """
    return with_prompts(with_instructions(data, base), base)


def _with_runtime(runtime: str | None) -> str:
    """What names the run's ``runtime``, if given, after the user config's path, as it stands in
    for the user config's runtime for every role the refused roles run on; nothing otherwise."""
    return "" if runtime is None else f" with --runtime {runtime}"


def write_checks(root: str, checks: ChecksProposal) -> None:
    """Make ``checks`` the verification steps and setup in ``root``'s file, replacing its steps
    and setup and leaving its other lines as they were, as
    :func:`~orbit.agent.domain.config_update.with_checks` does. Without a file, write the
    reference config there, making ``.orbit/`` if it's missing, with ``checks`` in place of its
    examples of steps and setup, as
    :func:`~orbit.agent.domain.config_update.reference_with_checks` puts them.

    Raises :class:`ConfigWriteFailed`, naming the file, when it can't be read, parsed or written.
    """
    path = Path(root) / CONFIG_PATH
    try:
        _write_checks(path, checks)
    except (OSError, UnicodeDecodeError, ConfigError) as exc:
        raise ConfigWriteFailed(f"Couldn't save the checks to {path}: {exc}") from exc


def _write_checks(path: Path, checks: ChecksProposal) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        text = with_checks(path.read_text(encoding="utf-8"), checks)
    else:
        text = reference_with_checks(REFERENCE.read_text(encoding="utf-8"), checks)
    write_whole(path, text)
