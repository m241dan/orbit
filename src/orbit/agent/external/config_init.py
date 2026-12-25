import os
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Literal, assert_never

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.config_update import (
    Additions,
    InstructionLines,
    add_instructions,
    instructions_copy,
    update_text,
)
from orbit.agent.external.built_in_roles import ROLE_DIRECTORY, read_instruction_files
from orbit.agent.external.config_file import CONFIG_PATH, REFERENCE
from orbit.agent.external.reference_config import LATER_HEADING
from orbit.agent.external.skill_files import (
    PROJECT_SKILLS,
    SKILL_DIRECTORY,
    skill_names,
    skill_paths,
)
from orbit.agent.external.user_config import USER_CONFIG_FILE, USER_REFERENCE
from orbit.agent.external.whole_files import create_whole, write_whole
from orbit.protocol.privacy import PRIVATE_DIRECTORY, SHARED_DIRECTORY


class ConfigExists(Exception):
    def __init__(self, path: Path) -> None:
        super().__init__(f"{path} already exists.")
        self.path = path


class UnknownSkill(Exception):
    def __init__(self, name: str, skills: tuple[str, ...]) -> None:
        super().__init__(f"No skill named {name}; orbit's skills are {', '.join(skills)}.")
        self.name = name
        self.skills = skills


type ExistingFile = Literal["keep", "replace"]

type FileCopy = Literal["copied", "kept"]

type SkillFiles = Literal["some copied", "none copied"]

type ConfigFile = Literal["written", "existing"]


@dataclass(frozen=True)
class InitResult:
    path: Path
    backup: Path | None = None


@dataclass(frozen=True)
class UpdateResult:
    path: Path
    additions: Additions | None = None


@dataclass(frozen=True)
class RolesResult:
    path: Path
    copied: dict[str, Path]
    kept: dict[str, Path]
    lines: InstructionLines
    config: ConfigFile = "existing"


@dataclass(frozen=True)
class SkillCopy:
    folder: Path
    copied: SkillFiles
    kept: tuple[Path, ...]


@dataclass(frozen=True)
class _ConfigKind:
    reference: Traversable
    directory_mode: int
    later_heading: str | None


_PROJECT = _ConfigKind(REFERENCE, SHARED_DIRECTORY, LATER_HEADING)

_USER = _ConfigKind(USER_REFERENCE, PRIVATE_DIRECTORY, None)


def init_config(root: Path, existing: ExistingFile) -> InitResult:
    """Write the reference config to the project file of the workspace at ``root``; with
    ``existing`` ``"replace"``, a file already there is first kept as the next free
    ``config.toml.bak.N``.

    Raises :class:`ConfigExists` when there's a file there and ``existing`` is ``"keep"``, leaving
    it as it was.
    """
    return _init(root / CONFIG_PATH, _PROJECT, existing)


def init_user_config(config_dir: Path, existing: ExistingFile) -> InitResult:
    """Write the user reference config to the user config in ``config_dir``, making ``config_dir``
    readable by its owner alone if it's missing; with ``existing`` ``"replace"``, a file already
    there is first kept as the next free ``config.toml.bak.N``.

    Raises :class:`ConfigExists` when there's a file there and ``existing`` is ``"keep"``, leaving
    it as it was.
    """
    return _init(config_dir / USER_CONFIG_FILE, _USER, existing)


def create_user_config(config_dir: Path) -> Path | None:
    """The user config in ``config_dir``, written as :func:`init_user_config` writes it; ``None`` if
    there's a file there already, even one another writer made first, which is left as it was."""
    try:
        return init_user_config(config_dir, "keep").path
    except ConfigExists:
        return None


def _init(path: Path, kind: _ConfigKind, existing: ExistingFile) -> InitResult:
    reference = kind.reference.read_text(encoding="utf-8")
    path.parent.mkdir(mode=kind.directory_mode, parents=True, exist_ok=True)
    return _write_reference(path, reference, existing)


def _write_reference(path: Path, reference: str, existing: ExistingFile) -> InitResult:
    match existing:
        case "keep":
            return _create_reference(path, reference)
        case "replace":
            backup = _back_up(path)
            write_whole(path, reference)
            return InitResult(path, backup)
        case _:
            assert_never(existing)


def _refuse_existing_before_temporary_file(path: Path) -> None:
    if os.path.lexists(path):
        raise ConfigExists(path)


def _create_reference(path: Path, reference: str) -> InitResult:
    _refuse_existing_before_temporary_file(path)
    try:
        create_whole(path, reference)
    except FileExistsError:
        raise ConfigExists(path) from None
    return InitResult(path)


def update_config(root: Path, today: Callable[[], date] = date.today) -> UpdateResult:
    """Add to the project file of the workspace at ``root`` what the reference config has that it
    doesn't mention, leaving it as it was if there's nothing to add; without a file, write the
    reference there.

    Raises :class:`ConfigError`, naming the file, when it isn't UTF-8 or valid TOML, leaving it as
    it was.
    """
    return _update(root / CONFIG_PATH, _PROJECT, today)


def update_user_config(config_dir: Path, today: Callable[[], date] = date.today) -> UpdateResult:
    """Add to the user config in ``config_dir`` what the user reference config has that it doesn't
    mention, leaving it as it was if there's nothing to add; without a file, write the user
    reference there.

    Raises :class:`ConfigError`, naming the file, when it isn't UTF-8 or valid TOML, leaving it as
    it was.
    """
    return _update(config_dir / USER_CONFIG_FILE, _USER, today)


def _update(path: Path, kind: _ConfigKind, today: Callable[[], date]) -> UpdateResult:
    text = _read_config_text(path)
    if text is None:
        return UpdateResult(_init(path, kind, "keep").path)
    with _name_errors_after(path):
        reference = kind.reference.read_text(encoding="utf-8")
        update = update_text(text, reference, today(), later_heading=kind.later_heading)
    if update.text != text:
        write_whole(path, update.text)
    return UpdateResult(path, update.additions)


def add_roles(root: Path, today: Callable[[], date] = date.today) -> RolesResult:
    """Copy each built-in role's instructions beside the project file of the workspace at ``root``,
    keeping a file already there, and point the roles at their copies in commented-out lines;
    without a project file, first write the reference config there.

    Raises :class:`ConfigError`, naming the file, when it isn't UTF-8 or valid TOML, leaving it as
    it was and copying nothing.
    """
    path = root / CONFIG_PATH
    reference = REFERENCE.read_text(encoding="utf-8")
    text = _read_config_text(path)
    config: ConfigFile = "written" if text is None else "existing"
    if text is None:
        init_config(root, "keep")
    current = reference if text is None else text
    built_in = read_instruction_files()
    with _name_errors_after(path):
        update = add_instructions(
            current, reference, tuple(built_in), today(), later_heading=LATER_HEADING
        )
    copied, kept = _copy_instructions(path.parent, built_in)
    if update.text != current:
        write_whole(path, update.text)
    return RolesResult(path, copied, kept, update.lines, config)


def add_skills(
    root: Path, names: Iterable[str], directory: Traversable = SKILL_DIRECTORY
) -> dict[str, SkillCopy]:
    """Copy the files of each of orbit's skills ``names`` names into the workspace at ``root``'s
    ``.orbit/skills/``, keeping a file already there.

    Raises :class:`UnknownSkill` for the first name that isn't one of orbit's skills, copying
    nothing, and :class:`ConfigError`, naming the folder, when one of orbit's can't be listed.
    """
    named = tuple(dict.fromkeys(names))
    known = skill_names(directory)
    for name in named:
        if name not in known:
            raise UnknownSkill(name, known)
    return {name: _copy_skill(directory / name, root / PROJECT_SKILLS / name) for name in named}


def _read_config_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from None


@contextmanager
def _name_errors_after(path: Path) -> Iterator[None]:
    try:
        yield
    except ConfigError as exc:
        raise ConfigError(f"{path}: {exc}") from None


def _copy_instructions(
    directory: Path, built_in: Mapping[str, str]
) -> tuple[dict[str, Path], dict[str, Path]]:
    targets = {name: directory / instructions_copy(name) for name in built_in}
    outcomes = {
        name: _copy_file(targets[name], (ROLE_DIRECTORY / file).read_text(encoding="utf-8"))
        for name, file in built_in.items()
    }
    return (
        {name: targets[name] for name in _having(outcomes, "copied")},
        {name: targets[name] for name in _having(outcomes, "kept")},
    )


def _copy_skill(source: Traversable, folder: Path) -> SkillCopy:
    files = dict(skill_paths(source))
    outcomes = {
        folder / path: _copy_file(folder / path, files[path].read_bytes().decode("utf-8"))
        for path in sorted(files)
    }
    copied: SkillFiles = "some copied" if "copied" in outcomes.values() else "none copied"
    return SkillCopy(folder, copied, _having(outcomes, "kept"))


def _having[K](outcomes: Mapping[K, FileCopy], outcome: FileCopy) -> tuple[K, ...]:
    return tuple(key for key, found in outcomes.items() if found == outcome)


def _copy_file(target: Path, text: str) -> FileCopy:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        create_whole(target, text)
    except FileExistsError:
        return "kept"
    return "copied"


def _back_up(path: Path) -> Path | None:
    number = 1
    while True:
        backup = path.with_name(f"{path.name}.bak.{number}")
        try:
            os.link(path, backup)
        except FileExistsError:
            number += 1
        except FileNotFoundError:
            return None
        else:
            return backup
