from collections.abc import Callable, Iterator
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.layers import PACKAGE, Layer
from orbit.agent.domain.skills import SkillFile, SkillFolder, SkillLibrary, load_skill_library
from orbit.wording import word_os_error

SKILL_DIRECTORY = files(__package__) / "skills"

PROJECT_SKILLS = ".orbit/skills"

BYTECODE_CACHE = "__pycache__"

type LayerOf = Callable[[str], Layer]


def read_skill_library(root: str, directory: Traversable = SKILL_DIRECTORY) -> SkillLibrary:
    """Raises :class:`ConfigError`, naming the file or folder, if a file can't be read or isn't
    UTF-8 text, a folder can't be listed, or a skill is invalid."""
    project = Path(root) / PROJECT_SKILLS
    package_folders = _read_folders(directory, _find_package_layer)
    project_folders = _read_folders(project, _find_project_layer) if project.is_dir() else {}
    return load_skill_library(package_folders, project_folders)


def _find_package_layer(path: str) -> Layer:
    return PACKAGE


def _find_project_layer(path: str) -> Layer:
    return Layer("project", path)


def skill_names(directory: Traversable = SKILL_DIRECTORY) -> tuple[str, ...]:
    """Raises :class:`ConfigError`, naming the folder, if it can't be listed."""
    return tuple(sorted(folder.name for folder in _folders(directory)))


def skill_paths(folder: Traversable, prefix: str = "") -> Iterator[tuple[str, Traversable]]:
    """Raises :class:`ConfigError`, naming the folder, if it or one in it can't be listed."""
    for entry in _visible(folder):
        path = f"{prefix}{entry.name}"
        if entry.is_dir():
            yield from () if entry.name == BYTECODE_CACHE else skill_paths(entry, f"{path}/")
        else:
            yield path, entry


def _read_folders(directory: Traversable, layer: LayerOf) -> dict[str, SkillFolder]:
    return {folder.name: _read_folder(folder, layer) for folder in _folders(directory)}


def _folders(directory: Traversable) -> Iterator[Traversable]:
    return (folder for folder in _visible(directory) if folder.is_dir())


def _read_folder(folder: Traversable, layer: LayerOf) -> SkillFolder:
    files = {path: _read_file(entry, layer) for path, entry in skill_paths(folder)}
    return SkillFolder(str(folder), files)


def _visible(folder: Traversable) -> Iterator[Traversable]:
    try:
        entries = tuple(folder.iterdir())
    except OSError as error:
        raise ConfigError(f"{folder}: couldn't be listed: {word_os_error(error)}.") from None
    return (entry for entry in entries if not entry.name.startswith("."))


def _read_file(path: Traversable, layer: LayerOf) -> SkillFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except OSError as error:
        raise ConfigError(f"{path}: couldn't be read: {word_os_error(error)}.") from None
    except UnicodeDecodeError:
        raise ConfigError(f"{path}: isn't UTF-8 text.") from None
    return SkillFile(text=text, layer=layer(str(path)), location=str(path))
