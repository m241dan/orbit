"""orbit init: a workspace's .orbit/config.toml started from orbit's reference config, brought
up to date with it, or given copies of the built-in roles' instructions to edit; and the
workspace given copies of orbit's skills to edit."""

import os
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from orbit.agent.api import (
    INVALID_CONFIG,
    ConfigError,
    ConfigExists,
    ExistingFile,
    InitResult,
    InstructionLines,
    RolesResult,
    SkillCopy,
    UnknownSkill,
    UpdateResult,
    add_roles,
    add_skills,
    init_config,
    init_user_config,
    instructions_setting,
    resolve_config_dir,
    update_config,
    update_user_config,
)
from orbit.cli.backend import resolve_workspace
from orbit.cli.errors import exit_on
from orbit.cli.options import ConfigDirOption

CONFIG_EXISTS = (
    "{path} already exists. Use orbit init --update to add the settings it doesn't mention, or"
    " --force to replace it (the old file is kept as a backup)."
)

USER_CONFIG_EXISTS = (
    "{path} already exists. Use orbit init --user --update to add the settings it doesn't"
    " mention, or --force to replace it (the old file is kept as a backup)."
)

WITH_USER = "--user writes your own config.toml, so it can't go with {option}."

CONFIG_DIR_WITHOUT_USER = (
    "--config-dir names your own config.toml's directory, so it goes with --user."
)

USER_WRITE_FAILED = "Couldn't write orbit's user reference config: "

USER_UPDATE_FAILED = "Couldn't update the config from orbit's user reference config: "

WITH_FORCE = "{option} keeps the file and --force replaces it, so they can't go together."

WRITTEN = "Every setting is commented out at its default; uncomment what you change."

NOTHING_TO_ADD = "Nothing to add."

WRITE_FAILED = "Couldn't write orbit's reference config: "

UPDATE_FAILED = "Couldn't update the config from orbit's reference config: "

ROLES_FAILED = "Couldn't copy the built-in roles' instructions: "

SKILLS_FAILED = "Couldn't copy orbit's skills: "

SWITCHES = "Uncommenting a role's instructions line switches that role to its copy: {headers}."

HEADERS_TOO = (
    "Uncommenting a role's commented-out header as well as its instructions line switches that"
    " role to its copy: {headers}."
)

INLINE = (
    "{header} is set inline or by dotted keys, so it has no table for a line: if it's an inline"
    " table, put {setting} inside it; if it's set by dotted keys, add {name}.{setting} beside"
    " them (roles.{name}.instructions at the top level)."
)

NO_LINES = "Each role's table already has an instructions line."

InitWorkspaceOption = Annotated[
    Path | None,
    typer.Option(
        "-C",
        "--workspace",
        help="The project to work on (default: the current directory). Inside a git"
        " repository, its top level.",
    ),
]
"""The workspace option, ``None`` when it isn't given, so that ``--user`` can refuse it."""

InitUpdateOption = Annotated[
    bool,
    typer.Option(
        "--update",
        help="Add the settings an existing .orbit/config.toml doesn't mention, commented out,"
        " without changing any of its lines.",
    ),
]

InitForceOption = Annotated[
    bool,
    typer.Option(
        "--force",
        help="Replace an existing .orbit/config.toml, or with --user your own config.toml,"
        " keeping it as the next free config.toml.bak.N beside it.",
    ),
]


InitRolesOption = Annotated[
    bool,
    typer.Option(
        "--roles",
        help="Copy each built-in role's instructions to .orbit/roles/<name>.md to edit, and add"
        " a commented-out line to its table that switches it to its copy once uncommented, with"
        " the table's header if that's commented out too.",
    ),
]


InitSkillOption = Annotated[
    list[str] | None,
    typer.Option(
        "--skill",
        metavar="NAME",
        help="Copy the named skill's files from orbit's own to .orbit/skills/<name>/ to edit,"
        " keeping files already there (repeatable); a copied file no longer gets orbit's"
        " updates.",
    ),
]

InitUserOption = Annotated[
    bool,
    typer.Option(
        "--user",
        help="Write your own config.toml in the config directory, every user setting commented"
        " out at its default.",
    ),
]


def init(
    # #lizard forgives(parameter_count): Typer takes each of the command's options as a parameter.
    workspace: InitWorkspaceOption = None,
    update: InitUpdateOption = False,
    force: InitForceOption = False,
    roles: InitRolesOption = False,
    skill: InitSkillOption = None,
    user: InitUserOption = False,
    config_dir: ConfigDirOption = None,
) -> None:
    """Write orbit's reference config to the workspace's .orbit/config.toml: every setting a
    project can change, commented out at its default under what it does.

    An existing file is left as it is, exiting with status 2, unless --update adds the settings
    it doesn't mention, commented out, each key in its table and each missing table at the end,
    or --force replaces it, after keeping it as config.toml.bak.1, or .bak.2 and so on if that's
    taken.

    --roles, by itself or after --update, copies each built-in role's instructions to
    .orbit/roles/<name>.md, keeping a file already there, and adds to each role's table without
    an instructions line a commented-out one naming the copy, writing the reference first if
    there's no file; the role keeps orbit's own instructions until the line is uncommented,
    with the table's header if that's commented out too. A role set only inline or by dotted
    keys gets no line, and is named for its line to be added by hand.

    --skill, by itself or after --update and --roles, copies each named skill's files from
    orbit's own to .orbit/skills/<name>/, keeping a file already there, without touching the
    config; a copied file replaces orbit's and no longer gets its updates. A name that isn't one
    of orbit's skills exits with status 2, copying nothing.

    --user writes orbit's user reference config to your own config.toml in the config directory
    instead (--config-dir, else as orbit serve resolves it), making the directory if it has to:
    every user setting commented out at its default. An existing file is left as it is, exiting
    with status 2, unless --update adds the user settings it doesn't mention, as above, or
    --force replaces it, keeping it as a numbered backup as above.
    """
    skills = tuple(skill or ())
    if user:
        _refuse_with_user(roles=roles, skills=bool(skills), workspace=workspace is not None)
        _init_user(config_dir, update=update, force=force)
        return
    _refuse_config_dir(config_dir)
    _init_project(workspace or Path("."), update=update, force=force, roles=roles, skills=skills)


def _init_project(
    workspace: Path, update: bool, force: bool, roles: bool, skills: tuple[str, ...]
) -> None:
    """Do what ``orbit init`` does to the workspace at ``workspace`` without ``--user``."""
    _refuse_with_force(force, update=update, roles=roles, skills=bool(skills))
    root = resolve_workspace(workspace)
    with (
        exit_on(ConfigExists, message=lambda exc: CONFIG_EXISTS.format(path=exc.path)),
        exit_on(ConfigError, message=lambda exc: f"{INVALID_CONFIG}{exc}"),
        exit_on(UnknownSkill),
    ):
        if update:
            _say(UPDATE_FAILED, lambda: _updated(update_config(root)))
        if roles:
            _say(ROLES_FAILED, lambda: _copied(add_roles(root), root))
        if skills:
            _say(SKILLS_FAILED, lambda: _skills_copied(add_skills(root, skills), root))
        if not any((update, roles, skills)):
            _say(WRITE_FAILED, lambda: _written(init_config(root, _existing(force))))


def _refuse_with_user(roles: bool, skills: bool, workspace: bool) -> None:
    """Exit with status 2 if ``--user`` is given with ``roles``, ``skills`` or ``workspace``,
    which work on a project."""
    for given, option in ((roles, "--roles"), (skills, "--skill"), (workspace, "-C")):
        if given:
            typer.echo(WITH_USER.format(option=option), err=True)
            raise typer.Exit(2)


def _refuse_config_dir(config_dir: Path | None) -> None:
    """Exit with status 2 if ``config_dir`` is given without ``--user``."""
    if config_dir is not None:
        typer.echo(CONFIG_DIR_WITHOUT_USER, err=True)
        raise typer.Exit(2)


def _init_user(config_dir: Path | None, update: bool, force: bool) -> None:
    """Write the user reference config to the user config in ``config_dir``, resolved as
    ``orbit serve`` resolves it, replacing a file there if ``force``, or, with ``update``, add
    to the file there what the user reference has that it doesn't mention."""
    _refuse_with_force(force, update=update, roles=False, skills=False)
    directory = resolve_config_dir(config_dir, os.environ)
    if update:
        with exit_on(ConfigError, message=lambda exc: f"{INVALID_CONFIG}{exc}"):
            _say(
                USER_UPDATE_FAILED,
                lambda: _updated(update_user_config(directory), "orbit's user reference config"),
            )
        return
    with exit_on(ConfigExists, message=lambda exc: USER_CONFIG_EXISTS.format(path=exc.path)):
        _say(
            USER_WRITE_FAILED,
            lambda: _written(
                init_user_config(directory, _existing(force)), "orbit's user reference config"
            ),
        )


def _refuse_with_force(force: bool, update: bool, roles: bool, skills: bool) -> None:
    """Exit with status 2 if ``force`` is given with ``update``, ``roles`` or ``skills``, which
    keep the file it replaces."""
    for given, option in ((update, "--update"), (roles, "--roles"), (skills, "--skill")):
        if force and given:
            typer.echo(WITH_FORCE.format(option=option), err=True)
            raise typer.Exit(2)


def _existing(force: bool) -> ExistingFile:
    """What writing the config does with a file already there: replaces it with ``force``,
    else keeps it."""
    return "replace" if force else "keep"


def _say(failed: str, step: Callable[[], str]) -> None:
    """Say what ``step`` says once done, exiting with status 2 after ``failed`` and the error if
    it raises ``OSError``."""
    with exit_on(OSError, message=lambda exc: f"{failed}{exc}"):
        said = step()
    typer.echo(said)


def _written(result: InitResult, what: str = "orbit's reference config") -> str:
    """What's said once ``result``, ``what`` was written, is written: where, where the old file
    was kept, and that every setting is commented out."""
    written = f"{what} to {result.path}."
    if result.backup is None:
        return f"Wrote {written}\n{WRITTEN}"
    return f"Kept the old file as {result.backup} and wrote {written}\n{WRITTEN}"


def _updated(result: UpdateResult, what: str = "orbit's reference config") -> str:
    """What's said once ``result`` is done: what was added to the file, and where, or that
    there was nothing to add; that ``what``, the reference, was written, if there was no
    file."""
    if result.additions is None:
        return _written(InitResult(result.path), what)
    added = _added(result.additions.keys, result.additions.tables)
    if not added:
        return NOTHING_TO_ADD
    return f"Added to {result.path}, commented out:" + "".join(f"\n  {line}" for line in added)


def _added(keys: dict[str, tuple[str, ...]], tables: tuple[str, ...]) -> list[str]:
    """A line per table the ``keys`` were added to, by its header, then one of the ``tables``
    and keys appended at the end, if there are any."""
    lines = [
        f"in {header or 'the top level'}: {', '.join(added)}" for header, added in keys.items()
    ]
    return [*lines, f"at the end: {', '.join(tables)}"] if tables else lines


def _copied(result: RolesResult, root: Path) -> str:
    """What's said once ``result`` is done in the workspace at ``root``: that the reference was
    written, if it was; each role's instructions copied or file kept; and the lines added to
    the file, and what uncommenting them does, and the roles set inline that were given none,
    or that there were none to add."""
    said = [_written(InitResult(result.path))] if result.config == "written" else []
    said += [
        f"Copied the {name}'s instructions to {path.relative_to(root)}."
        for name, path in result.copied.items()
    ]
    said += [f"Kept your {path.relative_to(root)}." for path in result.kept.values()]
    return "\n".join([*said, *_lines_added(result.path, result.lines)])


def _skills_copied(result: dict[str, SkillCopy], root: Path) -> str:
    """What's said once ``result`` is done in the workspace at ``root``: for each skill in
    turn, that its files were copied, if any were, then each file kept."""
    said: list[str] = []
    for name, copy in result.items():
        folder = copy.folder.relative_to(root)
        said += [f"Copied {name}'s files to {folder}/."] if copy.copied == "some copied" else []
        said += [f"Kept your {path.relative_to(root)}." for path in copy.kept]
    return "\n".join(said)


def _lines_added(path: Path, lines: InstructionLines) -> list[str]:
    """What's said of ``lines``' instructions lines added to the file at ``path``, then a line
    per role set inline that was given none; that every role's table has one, if neither."""
    inline = [
        INLINE.format(header=_header(name), name=name, setting=instructions_setting(name))
        for name in lines.inline
    ]
    return [*_added_lines(path, lines), *inline] or [NO_LINES]


def _added_lines(path: Path, lines: InstructionLines) -> list[str]:
    """A line per role whose table at ``path`` was given ``lines``' instructions line, then one
    per role whose table was appended with it, under where and over what uncommenting them does;
    none if there were none."""
    in_tables = lines.added + lines.commented
    if not in_tables and not lines.appended:
        return []
    added = [f"  in {_header(name)}: {instructions_setting(name)}" for name in in_tables]
    appended = [
        f"  at the end: {_header(name)}, with {instructions_setting(name)}"
        for name in lines.appended
    ]
    return [f"Added to {path}, commented out:", *added, *appended, *_switches(lines)]


def _switches(lines: InstructionLines) -> list[str]:
    """What uncommenting ``lines``' instructions lines does: for the roles under set headers,
    then for those under commented-out ones, if there are any."""
    said = ((SWITCHES, lines.added), (HEADERS_TOO, lines.under_commented_headers))
    return [
        message.format(headers=", ".join(map(_header, names))) for message, names in said if names
    ]


def _header(name: str) -> str:
    """Role ``name``'s table's header."""
    return f"[roles.{name}]"
