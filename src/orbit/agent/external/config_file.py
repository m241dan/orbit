from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from functools import partial
from importlib.resources import files
from pathlib import Path
from typing import Any

from orbit.agent.application.ports import ChecksUnreadable
from orbit.agent.domain.checks import CONFIG_PATH as CONFIG_PATH
from orbit.agent.domain.checks import ConfiguredChecks
from orbit.agent.domain.config import LayeredConfig, OrbitConfig, Package, load_layered
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.config_report import ConfigSources, Written
from orbit.agent.domain.habitat_settings import HabitatSettings, check_tmp_size, load_habitats
from orbit.agent.domain.known_skills import (
    check_skill_paths,
    keep_role_skills,
    keep_skill_mappings,
)
from orbit.agent.domain.layers import Layer, SharedRuntimeError, UserConfigError, with_runtime
from orbit.agent.domain.mapped_paths import list_mapped_paths
from orbit.agent.domain.skills import SkillMapping, inside_project
from orbit.agent.domain.skipped_settings import Kept, join_skipped
from orbit.agent.external.built_in_roles import read_built_in_roles, read_instruction_files
from orbit.agent.external.built_in_triggers import read_built_in_triggers, read_template_files
from orbit.agent.external.role_instructions import confirm_texts, with_instructions, with_prompts
from orbit.agent.external.runtimes import read_runtime_rules
from orbit.agent.external.skill_files import read_skill_library
from orbit.agent.external.toml_files import load_toml, read_toml
from orbit.agent.external.user_config import read_user_config, read_user_layer, read_user_roles

REFERENCE = files(__package__) / "reference" / "config.toml"


def read_config(root: str, config_dir: Path, runtime: str | None = None) -> OrbitConfig:
    """The configuration in ``root``'s file over the user config in ``config_dir`` and the
    defaults, ``runtime`` standing for every role that names none.

    Raises :class:`ConfigError`, naming the file at fault, if the project file, the user config,
    a role's instructions file, a trigger's prompt file or a skill can't be read or is invalid.
    """
    return _read_layered(root, config_dir, runtime).config


def read_checks(root: str, config_dir: Path, runtime: str | None = None) -> ConfiguredChecks:
    """The checks the configuration :func:`read_config` reads sets. Raises
    :class:`ChecksUnreadable`, naming the file, if a file can't be read or is invalid."""
    return _take_checks(lambda: read_config(root, config_dir, runtime))


def load_checks(
    root: str, text: str, config_dir: Path, runtime: str | None = None
) -> ConfiguredChecks:
    """The checks :func:`read_checks` would read in ``root`` were its project file ``text``,
    opening no file under ``root``: the roles' instructions and the triggers' prompts stay as
    ``text`` writes them, each file they name only confirmed a regular file inside ``root``,
    and no skill is read, only the skills' paths confirmed. Raises :class:`ChecksUnreadable`,
    naming the file, if the user config can't be read, ``text`` is invalid, or a file or path
    it names isn't there."""
    return _take_checks(lambda: _load_unopened(root, text, config_dir, runtime))


def _take_checks(read: Callable[[], OrbitConfig]) -> ConfiguredChecks:
    try:
        config = read()
    except (ConfigError, OSError) as exc:
        raise ChecksUnreadable(str(exc)) from exc
    return config.checks


def _load_unopened(root: str, text: str, config_dir: Path, runtime: str | None) -> OrbitConfig:
    read_project = partial(_load_project, text, Path(root))
    config = _read_files(root, config_dir, runtime, read_project).config
    _check_skill_paths(root, config)
    _check_tmp_size(root, config_dir, config)
    return config


def read_config_sources(root: str, config_dir: Path) -> ConfigSources:
    """Raises :class:`ConfigError` as :func:`read_config` does."""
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


@dataclass(frozen=True)
class _Project:
    """The project file's ``data``, and the path it was read from, ``named``, none when there's
    no file."""

    data: dict[str, Any]
    named: str | None


type _ReadProject = Callable[[Path], _Project]


def _read_project(path: Path) -> _Project:
    if not path.exists():
        return _Project({}, None)
    return _Project(read_toml(path, lambda table: _with_texts(table, path.parent)), str(path))


def _load_project(text: str, checkout: Path, path: Path) -> _Project:
    return _Project(
        load_toml(text, str(path), lambda table: confirm_texts(table, path.parent, checkout)),
        str(path),
    )


def _read_layered(
    root: str,
    config_dir: Path,
    runtime: str | None = None,
    read_project: _ReadProject = _read_project,
) -> LayeredConfig:
    files = _read_files(root, config_dir, runtime, read_project)
    skills = read_skill_library(root)
    library = replace(files, config=files.config.model_copy(update={"skill_library": skills}))
    roles = _keep_role_skills(root, library)
    layered = replace(roles, config=_keep_skill_mappings(root, roles.config))
    _check_tmp_size(root, config_dir, layered.config)
    return layered


def _keep_role_skills(root: str, layered: LayeredConfig) -> LayeredConfig:
    config = layered.config
    kept = {name: _keep_skills_of(root, layered, name) for name in config.roles}
    roles = {
        name: role.model_copy(update={"skills": kept[name].value})
        for name, role in config.roles.items()
    }
    return replace(layered, config=_add_skipped(config, join_skipped(kept.values()), roles=roles))


def _keep_skills_of(root: str, layered: LayeredConfig, name: str) -> Kept[tuple[str, ...]]:
    config = layered.config
    layer = layered.role_layers[name]["skills"]
    try:
        return keep_role_skills(name, config.roles[name].skills, layer.name, config.skill_library)
    except ConfigError as exc:
        raise ConfigError(f"{layer.path or Path(root) / CONFIG_PATH}: {exc}") from None


def _keep_skill_mappings(root: str, config: OrbitConfig) -> OrbitConfig:
    paths = _looked_for(config.skills)
    present, escaping = _present(root, paths), _escaping(root, paths)
    try:
        kept = keep_skill_mappings(config.skills, config.skill_library, present, escaping)
    except ConfigError as exc:
        raise ConfigError(f"{Path(root) / CONFIG_PATH}: {exc}") from None
    return _add_skipped(config, kept.skipped, skills=kept.value)


def _check_skill_paths(root: str, config: OrbitConfig) -> None:
    paths = _looked_for(config.skills)
    try:
        check_skill_paths(config.skills, _present(root, paths), _escaping(root, paths))
    except ConfigError as exc:
        raise ConfigError(f"{Path(root) / CONFIG_PATH}: {exc}") from None


def _add_skipped(config: OrbitConfig, skipped: Iterable[str], **update: object) -> OrbitConfig:
    return config.model_copy(update={**update, "skipped": (*config.skipped, *skipped)})


def _check_tmp_size(root: str, config_dir: Path, config: OrbitConfig) -> None:
    habitats = read_user_config(config_dir, load_habitats, HabitatSettings())
    try:
        check_tmp_size(config.habitat, habitats)
    except ConfigError as exc:
        raise ConfigError(f"{Path(root) / CONFIG_PATH}: {exc}") from None


def _looked_for(mappings: Iterable[SkillMapping]) -> set[str]:
    return {path for path in list_mapped_paths(mappings) if inside_project(path)}


def _present(root: str, paths: Iterable[str]) -> set[str]:
    return {path for path in paths if _in_project(Path(root) / path)}


def _escaping(root: str, paths: Iterable[str]) -> set[str]:
    top = Path(root).resolve()
    return {path for path in paths if not (Path(root) / path).resolve().is_relative_to(top)}


def _in_project(path: Path) -> bool:
    return path.is_file() or path.is_dir()


def _read_files(
    root: str, config_dir: Path, runtime: str | None, read_project: _ReadProject
) -> LayeredConfig:
    built_in = read_built_in_roles()
    package = Package(built_in, read_built_in_triggers())
    user = with_runtime(read_user_roles(config_dir, built_in), runtime)
    rules = read_runtime_rules(config_dir)
    path = Path(root) / CONFIG_PATH
    project = read_project(path)
    try:
        return load_layered(project.data, package, user, project.named, rules)
    except SharedRuntimeError as exc:
        raise ConfigError(f"{user.layer.path}{_with_runtime(runtime)}: {exc}") from None
    except UserConfigError as exc:
        raise ConfigError(f"{user.layer.path}: {exc}") from None
    except ConfigError as exc:
        raise ConfigError(f"{path}: {exc}") from None


def _with_texts(data: dict[str, Any], base: Path) -> dict[str, Any]:
    return with_prompts(with_instructions(data, base), base)


def _with_runtime(runtime: str | None) -> str:
    return "" if runtime is None else f" with --runtime {runtime}"
