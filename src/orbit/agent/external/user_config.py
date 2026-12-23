from collections.abc import Callable, Collection
from importlib.resources import files
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.habitat_settings import (
    HabitatSettings,
    ImageSettings,
    load_habitats,
    load_images,
)
from orbit.agent.domain.layers import Layer, UserRoles, load_user_roles
from orbit.agent.domain.remotes import REMOTE_PATHS, RemoteSettings, load_remotes
from orbit.agent.domain.runtimes import load_model_tables
from orbit.agent.domain.server import SERVER_PATHS, ServerSettings, load_server
from orbit.agent.domain.storage import StorageSettings, load_storage
from orbit.agent.external.role_instructions import with_instructions
from orbit.agent.external.toml_files import read_toml

USER_CONFIG_FILE = "config.toml"

USER_REFERENCE = files(__package__) / "reference" / "user-config.toml"


def read_storage(config_dir: Path) -> StorageSettings:
    """Raises :class:`ConfigError`, naming the file, if it can't be read or is invalid."""
    return read_user_config(config_dir, load_storage, StorageSettings())


def read_habitats(config_dir: Path) -> HabitatSettings:
    """Raises :class:`ConfigError`, naming the file, if it can't be read or is invalid."""
    return read_user_config(config_dir, load_habitats, HabitatSettings())


def read_images(config_dir: Path) -> ImageSettings:
    """Raises :class:`ConfigError`, naming the file, if it can't be read or is invalid."""
    return read_user_config(config_dir, load_images, ImageSettings())


def read_server(config_dir: Path) -> ServerSettings:
    """Raises :class:`ConfigError`, naming the file, if it can't be read or is invalid, as it is
    when the browsable root isn't a directory."""
    settings = read_user_config(config_dir, load_server, ServerSettings())
    return _resolve_browse_root(_resolve_paths(settings, SERVER_PATHS, config_dir), config_dir)


def _resolve_browse_root(settings: ServerSettings, config_dir: Path) -> ServerSettings:
    given = settings.browse_root
    if given is None:
        return settings
    root = Path(given).resolve()
    if not Path(given).is_absolute() or not root.is_dir():
        problem = f"server.browse_root: {given} isn't an absolute path to a directory"
        raise ConfigError(f"{config_dir / USER_CONFIG_FILE}: {problem}")
    return settings.model_copy(update={"browse_root": str(root)})


def read_remotes(config_dir: Path) -> dict[str, RemoteSettings]:
    """Raises :class:`ConfigError`, naming the file, if it can't be read or is invalid."""
    remotes: dict[str, RemoteSettings] = read_user_config(config_dir, load_remotes, {})
    return {
        name: _resolve_paths(remote, REMOTE_PATHS, config_dir) for name, remote in remotes.items()
    }


def read_user_roles(config_dir: Path, built_in: Collection[str]) -> UserRoles:
    """Raises :class:`ConfigError`, naming the file, if it or a personal role's instructions file
    can't be read or is invalid, as it is when it sets a built-in role's field other than its
    model, effort and runtime, a depth the planner doesn't have, or an unknown runtime."""
    layer = read_user_layer(config_dir)

    def load(data: dict[str, Any]) -> UserRoles:
        return load_user_roles(with_instructions(data, config_dir, built_in), layer, built_in)

    return read_user_config(config_dir, load, UserRoles(layer))


def read_user_models(config_dir: Path) -> dict[str, dict[str, str]]:
    """Raises :class:`ConfigError`, naming the file, if it can't be read or is invalid, as it is
    when it names a runtime this version of orbit doesn't know."""
    return read_user_config(config_dir, load_model_tables, {})


def read_user_layer(config_dir: Path) -> Layer:
    return Layer("user", str(config_dir / USER_CONFIG_FILE))


def _resolve_paths[M: BaseModel](settings: M, keys: tuple[str, ...], config_dir: Path) -> M:
    given = {key: getattr(settings, key) for key in keys}
    paths = {key: str(config_dir / Path(path).expanduser()) for key, path in given.items() if path}
    return settings.model_copy(update=paths)


def read_user_config[T](config_dir: Path, load: Callable[[dict[str, Any]], T], default: T) -> T:
    """Raises :class:`ConfigError`, naming the file, if it can't be read or is invalid."""
    path = config_dir / USER_CONFIG_FILE
    if not path.exists():
        return default
    return read_toml(path, load)
