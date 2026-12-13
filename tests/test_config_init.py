"""Starting a project's ``.orbit/config.toml`` from the reference config: written where there's
none, refused over one, and with ``"replace"`` replacing it after keeping it as a numbered backup;
bringing one up to date with it, adding what it doesn't mention; copying the built-in roles'
instructions beside it, with a commented-out line pointing each role at its copy; and copying
orbit's skills into the project's ``.orbit/skills/``; and starting the user's own
``config.toml`` from the user reference config, likewise, or only where there's none."""

import os
import re
import stat
from datetime import date
from pathlib import Path

import pytest

from orbit.agent.domain.config import LIMIT_KEYS
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.config_update import Additions, InstructionLines, add_instructions
from orbit.agent.domain.roles import ROLE_TABLES, Role
from orbit.agent.external.built_in_roles import (
    ROLE_DIRECTORY,
    read_built_in_roles,
    read_instruction_files,
)
from orbit.agent.external.config_file import CONFIG_PATH, REFERENCE, read_config
from orbit.agent.external.config_init import (
    ConfigExists,
    InitResult,
    RolesResult,
    SkillCopy,
    UnknownSkill,
    UpdateResult,
    add_roles,
    add_skills,
    create_user_config,
    init_config,
    init_user_config,
    update_config,
    update_user_config,
)
from orbit.agent.external.reference_config import LATER_HEADING, render_reference
from orbit.agent.external.skill_files import SKILL_DIRECTORY, skill_names, skill_paths
from orbit.agent.external.user_config import USER_CONFIG_FILE, USER_REFERENCE
from orbit.agent.external.user_reference import render_user_reference
from orbit.protocol import BUILT_IN_ROLE_NAMES

TODAY = date(2026, 10, 25)

SKILLS_DESCRIPTION = Role.model_fields["skills"].description or ""
"""The line describing a role's skills, uncommented."""

ADDED = "# Added by orbit init --update on 2026-10-25: settings this file didn't mention."

CODER_OPUS = '[roles.coder]\nmodel = "opus"\n'

OWN = """\
# Our configuration.

# Quick checks first.
[[verification.steps]]
name = "Lint"
command = ["ruff", "check"]

[[verification.steps]]
name = "Tests"
command = ["pytest"]

# Keep the environment in step with the lock file.
[setup]
command = ["uv", "sync"]
watch = ["uv.lock"]

[roles.coder]
model = "opus"
merge = false
"""


def write(root: Path, text: str) -> Path:
    """The project file of the workspace at ``root``, holding ``text``."""
    path = root / CONFIG_PATH
    path.parent.mkdir(parents=True)
    path.write_text(text)
    return path


def test_the_shipped_reference_is_the_reference_config() -> None:
    assert REFERENCE.read_text(encoding="utf-8") == render_reference()


def test_without_a_file_the_reference_is_written_in_a_new_orbit_directory(tmp_path: Path) -> None:
    result = init_config(tmp_path, "keep")
    path = tmp_path / CONFIG_PATH
    assert result == InitResult(path)
    assert path.read_text(encoding="utf-8") == render_reference()
    assert [p.name for p in path.parent.iterdir()] == ["config.toml"]


def test_an_existing_file_is_refused_and_left_as_it_was(tmp_path: Path) -> None:
    path = write(tmp_path, "fix_attempts = 3\n")
    with pytest.raises(ConfigExists) as raised:
        init_config(tmp_path, "keep")
    assert raised.value.path == path
    assert path.read_text() == "fix_attempts = 3\n"
    assert [p.name for p in path.parent.iterdir()] == ["config.toml"]


def test_replace_keeps_the_existing_file_as_the_first_backup(tmp_path: Path) -> None:
    path = write(tmp_path, "fix_attempts = 3\n")
    result = init_config(tmp_path, "replace")
    backup = path.with_name("config.toml.bak.1")
    assert result == InitResult(path, backup)
    assert backup.read_text() == "fix_attempts = 3\n"
    assert path.read_text(encoding="utf-8") == render_reference()


def test_replace_twice_keeps_both_earlier_files(tmp_path: Path) -> None:
    path = write(tmp_path, "fix_attempts = 3\n")
    init_config(tmp_path, "replace")
    result = init_config(tmp_path, "replace")
    second = path.with_name("config.toml.bak.2")
    assert result == InitResult(path, second)
    assert path.with_name("config.toml.bak.1").read_text() == "fix_attempts = 3\n"
    assert second.read_text(encoding="utf-8") == render_reference()
    assert path.read_text(encoding="utf-8") == render_reference()


def test_replace_takes_the_first_backup_number_that_is_free(tmp_path: Path) -> None:
    path = write(tmp_path, "fix_attempts = 3\n")
    path.with_name("config.toml.bak.1").write_text("older\n")
    result = init_config(tmp_path, "replace")
    second = path.with_name("config.toml.bak.2")
    assert result == InitResult(path, second)
    assert second.read_text() == "fix_attempts = 3\n"
    assert path.with_name("config.toml.bak.1").read_text() == "older\n"


def test_replace_without_a_file_writes_the_reference_with_no_backup(tmp_path: Path) -> None:
    result = init_config(tmp_path, "replace")
    path = tmp_path / CONFIG_PATH
    assert result == InitResult(path)
    assert path.read_text(encoding="utf-8") == render_reference()
    assert [p.name for p in path.parent.iterdir()] == ["config.toml"]


def test_an_orbit_directory_that_is_a_file_raises(tmp_path: Path) -> None:
    (tmp_path / ".orbit").write_text("")
    with pytest.raises(OSError):
        init_config(tmp_path, "keep")


def update(root: Path) -> UpdateResult:
    """The project file of the workspace at ``root`` updated on :data:`TODAY`."""
    return update_config(root, today=lambda: TODAY)


def block_starting(blocks: list[str], start: str) -> str:
    """The one of ``blocks`` that starts with ``start``."""
    [found] = [block for block in blocks if block.startswith(start)]
    return found


def fields_but_model(coder: str) -> list[str]:
    """The lines of the reference's block ``coder`` under its header but those of its model."""
    _, *lines = coder.split("\n")
    pairs = zip(lines[::2], lines[1::2], strict=True)
    return [line for pair in pairs if not pair[1].startswith("# model") for line in pair]


def test_update_without_a_file_writes_the_reference(tmp_path: Path) -> None:
    result = update(tmp_path)
    path = tmp_path / CONFIG_PATH
    assert result == UpdateResult(path)
    assert path.read_text(encoding="utf-8") == render_reference()


def test_update_adds_a_roles_other_fields_after_its_line_and_the_other_tables_at_the_end(
    tmp_path: Path,
) -> None:
    path = write(tmp_path, CODER_OPUS)
    update(tmp_path)
    # The reference's blocks: its header, the limits, the example step, setup and habitat, the line
    # introducing the roles, a block per role, the line introducing the triggers, a block per
    # trigger, then the example of skills and a block per later-version setting.
    _, limits, *rest = render_reference().removesuffix("\n").split("\n\n")
    roles_line = block_starting(rest, "# The roles agents work in")
    triggers_line = block_starting(rest, "# The triggers that turn events")
    coder = block_starting(rest, "# [roles.coder]")
    left_out = (roles_line, triggers_line, coder)
    appended = "\n\n".join(block for block in rest if block not in left_out)
    fields = fields_but_model(coder)
    expected = [limits, "", *CODER_OPUS.splitlines(), *fields, "", ADDED, "", appended]
    assert path.read_text(encoding="utf-8") == "\n".join(expected) + "\n"


LENSES = ("fit", "bugs", "tests", "logic", "security", "performance")
"""The per-commit lenses, in the order their reviewers and triggers are shipped."""


OTHER_ROLE_TABLES = tuple(
    table
    for name in BUILT_IN_ROLE_NAMES
    for table in (f"[roles.{name}]", f"[roles.{name}.tools]")
    if table != "[roles.coder]"
)
"""The built-in roles' tables, each followed by its tools table, but the coder's own."""


def test_update_says_what_it_added_where(tmp_path: Path) -> None:
    path = write(tmp_path, CODER_OPUS)
    assert update(tmp_path) == UpdateResult(
        path,
        Additions(
            keys={
                "": LIMIT_KEYS,
                "[roles.coder]": tuple(
                    key
                    for key in Role.model_fields
                    if key not in {"model", "depth", *ROLE_TABLES}  # depth is the planner's.
                ),
            },
            tables=(
                "[[verification.steps]]",
                "[verification.sets.mutation]",
                "[setup]",
                "[habitat]",
                *OTHER_ROLE_TABLES,
                "[roles.license-reviewer]",
                *(f"[triggers.{lens}-review]" for lens in LENSES),
                "[triggers.merge-pass]",
                "[triggers.super-merge-pass]",
                "[triggers.super-review]",
                "[triggers.knowledge-review]",
                "[triggers.knowledge-sweep]",
                "[triggers.super-fix-review]",
                "[triggers.startup-check]",
                "[triggers.startup-fix]",
                "[triggers.overview]",
                "[[skills]]",
                "[mcp.github]",
                "[mcp.semgrep]",
                "[roles.license-reviewer.tools]",
                "[models.local-coder]",
            ),
        ),
    )


def test_updating_again_adds_nothing_and_leaves_the_file_alone(tmp_path: Path) -> None:
    path = write(tmp_path, CODER_OPUS)
    update(tmp_path)
    text = path.read_text(encoding="utf-8")
    inode = path.stat().st_ino
    assert update(tmp_path) == UpdateResult(path, Additions())
    assert path.read_text(encoding="utf-8") == text
    assert path.stat().st_ino == inode


def test_update_with_nothing_to_add_leaves_the_files_contents_and_mtime(tmp_path: Path) -> None:
    path = write(tmp_path, CODER_OPUS)
    update(tmp_path)
    text = path.read_text(encoding="utf-8")
    os.utime(path, ns=(1_000_000_000, 1_000_000_000))
    assert update(tmp_path) == UpdateResult(path, Additions())
    assert path.read_text(encoding="utf-8") == text
    assert path.stat().st_mtime_ns == 1_000_000_000


def test_update_keeps_every_line_of_the_file_unchanged_and_in_order(tmp_path: Path) -> None:
    path = write(tmp_path, OWN)
    update(tmp_path)
    lines = iter(path.read_text(encoding="utf-8").splitlines())
    assert all(line in lines for line in OWN.splitlines())


def test_update_doesnt_add_a_key_its_table_has_commented_out(tmp_path: Path) -> None:
    path = write(tmp_path, f"{CODER_OPUS}# merge = true\n")
    result = update(tmp_path)
    assert result.additions is not None
    assert "merge" not in result.additions.keys["[roles.coder]"]
    text = path.read_text(encoding="utf-8")
    coder_table = text[text.index("[roles.coder]") :].split("\n\n", 1)[0]
    assert coder_table.count("# merge = true") == 1


def test_update_adds_each_roles_skills_line_under_its_description(tmp_path: Path) -> None:
    reference = render_reference()
    skills = re.compile(rf"# {re.escape(SKILLS_DESCRIPTION)}\n# skills[ :].*\n")
    path = write(tmp_path, skills.sub("", reference))
    result = update(tmp_path)
    assert result.additions == Additions(
        keys={f"[roles.{name}]": ("skills",) for name in BUILT_IN_ROLE_NAMES}
    )
    assert path.read_text(encoding="utf-8") == reference
    assert len(skills.findall(reference)) == len(BUILT_IN_ROLE_NAMES)


LATER = f"# {LATER_HEADING}"


def own_security_reviewer() -> str:
    """The reference's settings of this version, the example role's table set with ``x`` as its
    instructions."""
    current = render_reference().partition(LATER)[0]
    return current.replace("# [roles.license-reviewer]\n", "[roles.license-reviewer]\n").replace(
        '# instructions = "roles/license-reviewer.md"', 'instructions = "x"'
    )


def test_update_appends_the_later_settings_a_file_lacks_under_their_heading(
    tmp_path: Path,
) -> None:
    text = own_security_reviewer()
    path = write(tmp_path, text)
    update(tmp_path)
    later = render_reference().partition(LATER)[2]
    assert path.read_text(encoding="utf-8") == f"{text}{ADDED}\n\n{LATER}{later}"


def test_update_gives_a_role_of_the_files_own_no_later_key(tmp_path: Path) -> None:
    text = own_security_reviewer()
    path = write(tmp_path, text)
    result = update(tmp_path)
    assert result.additions is not None
    assert result.additions.keys == {}
    assert path.read_text(encoding="utf-8").partition(ADDED)[0] == text


def test_update_appends_a_later_table_alone_under_the_heading(tmp_path: Path) -> None:
    text, models, rest = render_reference().partition("# A model endpoint")
    path = write(tmp_path, text)
    update(tmp_path)
    assert path.read_text(encoding="utf-8") == f"{text}{ADDED}\n\n{LATER}\n\n{models}{rest}"


def test_updating_again_adds_no_second_heading(tmp_path: Path) -> None:
    path = write(tmp_path, own_security_reviewer())
    update(tmp_path)
    text = path.read_text(encoding="utf-8")
    assert update(tmp_path) == UpdateResult(path, Additions())
    assert path.read_text(encoding="utf-8") == text
    assert text.count(LATER) == 1


def test_update_refuses_a_file_that_isnt_toml_naming_it(tmp_path: Path) -> None:
    path = write(tmp_path, "[roles.coder\n")
    with pytest.raises(ConfigError) as raised:
        update(tmp_path)
    assert str(raised.value).startswith(f"{path}: ")
    assert path.read_text() == "[roles.coder\n"


def test_update_refuses_a_file_that_isnt_utf8_naming_it(tmp_path: Path) -> None:
    path = write(tmp_path, "")
    path.write_bytes(b"\xff\n")
    with pytest.raises(ConfigError) as raised:
        update(tmp_path)
    assert str(raised.value).startswith(f"{path}: ")
    assert path.read_bytes() == b"\xff\n"


def test_update_raises_when_it_cant_read_the_file(tmp_path: Path) -> None:
    (tmp_path / ".orbit").write_text("")
    with pytest.raises(OSError):
        update(tmp_path)


BUILT_IN = read_instruction_files()
"""The Markdown file each built-in role's instructions are in, by role."""

NAMES = tuple(BUILT_IN)


def add(root: Path) -> RolesResult:
    """The built-in roles' instructions added to the workspace at ``root`` on :data:`TODAY`."""
    return add_roles(root, today=lambda: TODAY)


def copies(root: Path, *but: str) -> dict[str, Path]:
    """Where each built-in role's instructions are copied in the workspace at ``root``, by role,
    but those of the roles ``but`` names."""
    return {name: root / ".orbit" / "roles" / f"{name}.md" for name in NAMES if name not in but}


def test_roles_without_a_file_write_the_reference_with_a_line_in_each_roles_table(
    tmp_path: Path,
) -> None:
    result = add(tmp_path)
    path = tmp_path / CONFIG_PATH
    assert result == RolesResult(
        path, copies(tmp_path), {}, InstructionLines(commented=NAMES), config="written"
    )
    reference = render_reference()
    expected = add_instructions(reference, reference, NAMES, TODAY).text
    assert path.read_text(encoding="utf-8") == expected


def test_roles_copy_each_built_in_roles_instructions_as_orbit_ships_them(tmp_path: Path) -> None:
    add(tmp_path)
    for name, path in copies(tmp_path).items():
        built_in = (ROLE_DIRECTORY / BUILT_IN[name]).read_text(encoding="utf-8")
        assert path.read_text(encoding="utf-8") == built_in


def test_roles_keep_a_copy_already_there_and_name_it(tmp_path: Path) -> None:
    write(tmp_path, "fix_attempts = 3\n")
    mine = tmp_path / ".orbit" / "roles" / "coder.md"
    mine.parent.mkdir()
    mine.write_text("My coder.\n")
    result = add(tmp_path)
    assert (result.copied, result.kept) == (copies(tmp_path, "coder"), {"coder": mine})
    assert mine.read_text() == "My coder.\n"


def test_roles_copy_only_the_one_copy_missing_and_keep_the_rest(tmp_path: Path) -> None:
    add(tmp_path)
    missing = copies(tmp_path)["coder"]
    missing.unlink()
    result = add(tmp_path)
    assert (result.copied, result.kept) == ({"coder": missing}, copies(tmp_path, "coder"))
    assert result.config == "existing"


def test_roles_append_each_role_table_a_file_lacks_and_roles_load_unchanged(
    tmp_path: Path,
) -> None:
    path = write(tmp_path, "fix_attempts = 3\n")
    result = add(tmp_path)
    assert result == RolesResult(path, copies(tmp_path), {}, InstructionLines(appended=NAMES))
    text = path.read_text(encoding="utf-8")
    assert [f"# [roles.{name}]" in text for name in NAMES] == [True] * len(NAMES)
    assert text.count('\n# instructions = "roles/') == len(NAMES)
    config = read_config(str(tmp_path), tmp_path / "config")
    assert config.roles == read_built_in_roles()
    assert config.fix_attempts == 3


def test_roles_keep_every_line_of_the_file_unchanged_and_in_order(tmp_path: Path) -> None:
    path = write(tmp_path, OWN)
    result = add(tmp_path)
    assert result.lines == InstructionLines(
        added=("coder",), appended=tuple(name for name in NAMES if name != "coder")
    )
    lines = iter(path.read_text(encoding="utf-8").splitlines())
    assert all(line in lines for line in OWN.splitlines())


def test_roles_add_no_line_to_a_role_setting_its_instructions(tmp_path: Path) -> None:
    path = write(tmp_path, '[roles.coder]\ninstructions = "x.md"\n')
    result = add(tmp_path)
    lines = result.lines
    assert "coder" not in lines.added + lines.commented + lines.appended + lines.inline
    assert path.read_text(encoding="utf-8").startswith('[roles.coder]\ninstructions = "x.md"\n\n')
    assert '# instructions = "roles/coder.md"' not in path.read_text(encoding="utf-8")


def test_roles_again_copy_and_add_nothing_and_leave_the_file_alone(tmp_path: Path) -> None:
    add(tmp_path)
    path = tmp_path / CONFIG_PATH
    text = path.read_text(encoding="utf-8")
    inode = path.stat().st_ino
    assert add(tmp_path) == RolesResult(path, {}, copies(tmp_path), InstructionLines())
    assert path.read_text(encoding="utf-8") == text
    assert path.stat().st_ino == inode


def test_roles_refuse_a_file_that_isnt_toml_naming_it_and_copy_nothing(tmp_path: Path) -> None:
    path = write(tmp_path, "[roles.coder\n")
    with pytest.raises(ConfigError) as raised:
        add(tmp_path)
    assert str(raised.value).startswith(f"{path}: ")
    assert path.read_text() == "[roles.coder\n"
    assert not (tmp_path / ".orbit" / "roles").exists()


def test_roles_refuse_a_file_that_isnt_utf8_naming_it(tmp_path: Path) -> None:
    path = write(tmp_path, "")
    path.write_bytes(b"\xff\n")
    with pytest.raises(ConfigError) as raised:
        add(tmp_path)
    assert str(raised.value).startswith(f"{path}: ")
    assert path.read_bytes() == b"\xff\n"


def test_roles_raise_when_they_cant_read_the_file(tmp_path: Path) -> None:
    (tmp_path / ".orbit").write_text("")
    with pytest.raises(OSError):
        add(tmp_path)


# Copying orbit's skills

SKILLS = ".orbit/skills"


def shipped_files(name: str) -> dict[str, str]:
    """The text of each file of the skill ``name`` orbit ships, at any depth, by its path in the
    folder."""
    entries = skill_paths(SKILL_DIRECTORY / name)
    return {path: entry.read_bytes().decode("utf-8") for path, entry in entries}


def copied_files(folder: Path) -> dict[str, str]:
    """The text of each file under ``folder``, at any depth, by its path relative to it."""
    files = (path for path in folder.rglob("*") if path.is_file())
    return {path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8") for path in files}


def skill_file(directory: Path, path: str, text: str) -> Path:
    """The file at ``path`` under ``directory``, made with its folders, holding ``text``."""
    file = directory / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")
    return file


def test_a_skill_is_copied_whole_with_the_shipped_text(tmp_path: Path) -> None:
    result = add_skills(tmp_path, ["python"])
    folder = tmp_path / SKILLS / "python"
    assert result == {"python": SkillCopy(folder, copied="some copied", kept=())}
    assert copied_files(folder) == shipped_files("python")


def test_skills_are_copied_without_writing_the_project_file(tmp_path: Path) -> None:
    add_skills(tmp_path, ["python"])
    assert [path.name for path in (tmp_path / ".orbit").iterdir()] == ["skills"]


def test_skills_leave_the_project_file_as_it_was(tmp_path: Path) -> None:
    path = write(tmp_path, "[roles.coder\n")
    add_skills(tmp_path, ["python"])
    assert path.read_text() == "[roles.coder\n"


def test_a_skill_file_already_there_is_kept_and_named(tmp_path: Path) -> None:
    mine = skill_file(tmp_path / SKILLS, "python/tests.md", "# Our tests\n")
    result = add_skills(tmp_path, ["python"])
    assert result == {"python": SkillCopy(mine.parent, copied="some copied", kept=(mine,))}
    assert mine.read_text(encoding="utf-8") == "# Our tests\n"
    others = copied_files(mine.parent)
    del others["tests.md"]
    texts = shipped_files("python")
    del texts["tests.md"]
    assert others == texts


def test_a_skill_copied_again_copies_nothing_and_keeps_every_file_in_path_order(
    tmp_path: Path,
) -> None:
    add_skills(tmp_path, ["python"])
    folder = tmp_path / SKILLS / "python"
    kept = tuple(folder / path for path in sorted(shipped_files("python")))
    assert add_skills(tmp_path, ["python"]) == {"python": SkillCopy(folder, "none copied", kept)}


def test_a_skill_with_one_file_missing_copies_it_and_keeps_the_rest_in_path_order(
    tmp_path: Path,
) -> None:
    add_skills(tmp_path, ["python"])
    folder = tmp_path / SKILLS / "python"
    (folder / "tests.md").unlink()
    kept = tuple(folder / path for path in sorted(shipped_files("python")) if path != "tests.md")
    assert add_skills(tmp_path, ["python"]) == {"python": SkillCopy(folder, "some copied", kept)}
    assert (folder / "tests.md").read_text(encoding="utf-8") == shipped_files("python")["tests.md"]


def test_skills_are_copied_in_the_order_named(tmp_path: Path) -> None:
    result = add_skills(tmp_path, ["python", "cpp"])
    assert list(result) == ["python", "cpp"]
    assert copied_files(tmp_path / SKILLS / "cpp") == shipped_files("cpp")


def test_a_skill_named_twice_is_copied_once(tmp_path: Path) -> None:
    result = add_skills(tmp_path, ["python", "python"])
    assert result == {
        "python": SkillCopy(tmp_path / SKILLS / "python", copied="some copied", kept=())
    }


def test_an_unknown_skill_is_refused_naming_every_skill_before_copying_any(
    tmp_path: Path,
) -> None:
    names = ", ".join(skill_names())
    with pytest.raises(UnknownSkill) as raised:
        add_skills(tmp_path, ["python", "pyton"])
    assert str(raised.value) == f"No skill named pyton; orbit's skills are {names}."
    assert names.startswith("application, code-style, ")
    assert not (tmp_path / ".orbit").exists()


def test_a_skills_files_in_subfolders_are_copied_and_hidden_ones_left_out(
    tmp_path: Path,
) -> None:
    shipped = tmp_path / "shipped"
    skill_file(shipped, "python/SKILL.md", "# Python\n")
    skill_file(shipped, "python/scripts/lint/run.sh", "#!/bin/sh\n")
    skill_file(shipped, "python/.notes.md", "Notes.\n")
    skill_file(shipped, "python/scripts/.cache/run.sh", "Cached.\n")
    root = tmp_path / "project"
    add_skills(root, ["python"], shipped)
    assert copied_files(root / SKILLS / "python") == {
        "SKILL.md": "# Python\n",
        "scripts/lint/run.sh": "#!/bin/sh\n",
    }


def test_a_skill_is_copied_as_written(tmp_path: Path) -> None:
    shipped = tmp_path / "shipped"
    skill_file(shipped, "python/run.bat", "").write_bytes("echo café\r\n".encode())
    root = tmp_path / "project"
    add_skills(root, ["python"], shipped)
    assert (root / SKILLS / "python" / "run.bat").read_bytes() == "echo café\r\n".encode()


@pytest.mark.parametrize("name", [".drafts", "README.md"])
def test_hidden_folders_and_files_beside_the_skills_arent_skills(tmp_path: Path, name: str) -> None:
    shipped = tmp_path / "shipped"
    skill_file(shipped, "python/SKILL.md", "# Python\n")
    skill_file(shipped, ".drafts/SKILL.md", "Not a skill.\n")
    skill_file(shipped, "README.md", "The skills.\n")
    with pytest.raises(UnknownSkill) as raised:
        add_skills(tmp_path / "project", [name], shipped)
    assert str(raised.value) == f"No skill named {name}; orbit's skills are python."


def test_skills_raise_when_they_cant_be_copied(tmp_path: Path) -> None:
    (tmp_path / ".orbit").write_text("")
    with pytest.raises(OSError):
        add_skills(tmp_path, ["python"])


def test_the_shipped_user_reference_is_the_user_reference_config() -> None:
    assert USER_REFERENCE.read_text(encoding="utf-8") == render_user_reference()


def test_without_a_config_dir_the_user_reference_is_written_in_a_private_new_one(
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "config" / "orbit"
    result = init_user_config(config_dir, "keep")
    path = config_dir / USER_CONFIG_FILE
    assert result == InitResult(path)
    assert path.read_text(encoding="utf-8") == render_user_reference()
    assert stat.S_IMODE(config_dir.stat().st_mode) == 0o700


def test_missing_parents_of_the_config_dir_are_made_and_only_the_config_dir_is_private(
    tmp_path: Path,
) -> None:
    parent = tmp_path / "x" / "cfg"
    config_dir = parent / "orbit"
    init_user_config(config_dir, "keep")
    assert parent.is_dir()
    assert stat.S_IMODE(config_dir.stat().st_mode) == 0o700


def test_an_existing_user_config_is_refused_and_left_as_it_was(tmp_path: Path) -> None:
    path = tmp_path / USER_CONFIG_FILE
    path.write_text("[server]\nport = 8000\n")
    with pytest.raises(ConfigExists) as raised:
        init_user_config(tmp_path, "keep")
    assert raised.value.path == path
    assert path.read_text() == "[server]\nport = 8000\n"
    assert [p.name for p in tmp_path.iterdir()] == [USER_CONFIG_FILE]


def test_replace_keeps_the_existing_user_config_as_the_first_backup(tmp_path: Path) -> None:
    path = tmp_path / USER_CONFIG_FILE
    path.write_text("[server]\nport = 8000\n")
    result = init_user_config(tmp_path, "replace")
    backup = path.with_name("config.toml.bak.1")
    assert result == InitResult(path, backup)
    assert backup.read_text() == "[server]\nport = 8000\n"
    assert path.read_text(encoding="utf-8") == render_user_reference()


def test_replace_twice_keeps_both_earlier_user_configs(tmp_path: Path) -> None:
    path = tmp_path / USER_CONFIG_FILE
    path.write_text("[server]\nport = 8000\n")
    init_user_config(tmp_path, "replace")
    result = init_user_config(tmp_path, "replace")
    second = path.with_name("config.toml.bak.2")
    assert result == InitResult(path, second)
    assert path.with_name("config.toml.bak.1").read_text() == "[server]\nport = 8000\n"
    assert second.read_text(encoding="utf-8") == render_user_reference()
    assert path.read_text(encoding="utf-8") == render_user_reference()


def test_replace_without_a_user_config_writes_the_user_reference_with_no_backup(
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "config"
    result = init_user_config(config_dir, "replace")
    path = config_dir / USER_CONFIG_FILE
    assert result == InitResult(path)
    assert path.read_text(encoding="utf-8") == render_user_reference()
    assert [p.name for p in config_dir.iterdir()] == [USER_CONFIG_FILE]
    assert stat.S_IMODE(config_dir.stat().st_mode) == 0o700


def test_a_config_dir_that_is_a_file_raises_os_error(tmp_path: Path) -> None:
    config_dir = tmp_path / "orbit"
    config_dir.write_text("")
    with pytest.raises(OSError):
        init_user_config(config_dir, "keep")


def update_user(config_dir: Path) -> UpdateResult:
    """The user config in ``config_dir`` updated on :data:`TODAY`."""
    return update_user_config(config_dir, today=lambda: TODAY)


SERVER_PORT = "[server]\nport = 8000\n"


def test_user_update_without_a_file_writes_the_user_reference(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    result = update_user(config_dir)
    path = config_dir / USER_CONFIG_FILE
    assert result == UpdateResult(path)
    assert path.read_text(encoding="utf-8") == render_user_reference()
    assert stat.S_IMODE(config_dir.stat().st_mode) == 0o700


def test_user_update_of_the_reference_adds_nothing_and_leaves_the_file(tmp_path: Path) -> None:
    path = tmp_path / USER_CONFIG_FILE
    path.write_text(render_user_reference(), encoding="utf-8")
    inode = path.stat().st_ino
    assert update_user(tmp_path) == UpdateResult(path, Additions())
    assert path.read_text(encoding="utf-8") == render_user_reference()
    assert path.stat().st_ino == inode


def test_user_update_with_nothing_to_add_leaves_the_files_contents_and_mtime(
    tmp_path: Path,
) -> None:
    path = tmp_path / USER_CONFIG_FILE
    path.write_text(render_user_reference(), encoding="utf-8")
    os.utime(path, ns=(1_000_000_000, 1_000_000_000))
    assert update_user(tmp_path) == UpdateResult(path, Additions())
    assert path.read_text(encoding="utf-8") == render_user_reference()
    assert path.stat().st_mtime_ns == 1_000_000_000


def test_user_update_adds_a_tables_other_keys_after_it_and_the_other_tables_at_the_end(
    tmp_path: Path,
) -> None:
    path = tmp_path / USER_CONFIG_FILE
    path.write_text(SERVER_PORT)
    result = update_user(tmp_path)
    text = path.read_text(encoding="utf-8")
    server, appended = text.split(f"\n\n{ADDED}\n\n")
    blocks = render_user_reference().removesuffix("\n").split("\n\n")
    reference_server = block_starting(blocks, "# [server]")
    _, *pairs = reference_server.split("\n")
    others = [
        line
        for description, key in zip(pairs[::2], pairs[1::2], strict=True)
        if not key.startswith("# port ")
        for line in (description, key)
    ]
    assert server.split("\n") == [*SERVER_PORT.splitlines(), *others]
    assert reference_server not in appended
    assert block_starting(blocks, "# [storage]") in appended
    assert result.additions is not None
    assert result.additions.keys == {
        "[server]": tuple(re.split("[ :]", line.removeprefix("# "))[0] for line in others[1::2])
    }
    assert result.additions.tables[0] == "[storage]"
    assert "[server]" not in result.additions.tables


def test_user_update_refuses_a_file_that_isnt_toml_naming_it(tmp_path: Path) -> None:
    path = tmp_path / USER_CONFIG_FILE
    path.write_text("[server\n")
    with pytest.raises(ConfigError) as raised:
        update_user(tmp_path)
    assert str(raised.value).startswith(f"{path}: ")
    assert path.read_text() == "[server\n"


def test_user_update_refuses_a_file_that_isnt_utf8_naming_it(tmp_path: Path) -> None:
    path = tmp_path / USER_CONFIG_FILE
    path.write_bytes(b"\xff\n")
    with pytest.raises(ConfigError) as raised:
        update_user(tmp_path)
    assert str(raised.value).startswith(f"{path}: ")
    assert path.read_bytes() == b"\xff\n"


def test_create_without_a_user_config_writes_the_user_reference(tmp_path: Path) -> None:
    path = tmp_path / USER_CONFIG_FILE
    assert create_user_config(tmp_path) == path
    assert path.read_text(encoding="utf-8") == render_user_reference()


def test_create_again_returns_none_and_leaves_the_file(tmp_path: Path) -> None:
    path = create_user_config(tmp_path)
    assert path is not None
    inode = path.stat().st_ino
    assert create_user_config(tmp_path) is None
    assert path.read_text(encoding="utf-8") == render_user_reference()
    assert path.stat().st_ino == inode


def test_create_without_a_config_dir_makes_a_private_one(tmp_path: Path) -> None:
    config_dir = tmp_path / "config" / "orbit"
    assert create_user_config(config_dir) == config_dir / USER_CONFIG_FILE
    assert stat.S_IMODE(config_dir.stat().st_mode) == 0o700


@pytest.mark.parametrize("data", [b"", b"[server\n", b"\xff\n"])
def test_create_leaves_an_existing_user_config_as_it_was(tmp_path: Path, data: bytes) -> None:
    path = tmp_path / USER_CONFIG_FILE
    path.write_bytes(data)
    assert create_user_config(tmp_path) is None
    assert path.read_bytes() == data
    assert [p.name for p in tmp_path.iterdir()] == [USER_CONFIG_FILE]


def test_create_keeps_the_file_a_concurrent_writer_wrote_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / USER_CONFIG_FILE
    link = os.link

    def beaten(source: Path, target: Path) -> None:
        Path(target).write_text("theirs\n")
        link(source, target)

    monkeypatch.setattr(os, "link", beaten)
    assert create_user_config(tmp_path) is None
    assert path.read_text() == "theirs\n"
    assert [p.name for p in tmp_path.iterdir()] == [USER_CONFIG_FILE]


def test_create_under_a_regular_file_raises_os_error(tmp_path: Path) -> None:
    (tmp_path / "orbit").write_text("")
    with pytest.raises(OSError):
        create_user_config(tmp_path / "orbit" / "config")


def test_create_in_a_read_only_config_dir_raises_os_error(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir(mode=0o500)
    try:
        with pytest.raises(OSError):
            create_user_config(config_dir)
    finally:
        config_dir.chmod(0o700)


def test_create_in_a_read_only_config_dir_with_a_user_config_returns_none_and_leaves_it(
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    path = config_dir / USER_CONFIG_FILE
    path.write_text("mine\n")
    config_dir.chmod(0o500)
    try:
        assert create_user_config(config_dir) is None
    finally:
        config_dir.chmod(0o700)
    assert path.read_text() == "mine\n"


def test_an_existing_user_config_in_a_read_only_config_dir_is_refused(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    path = config_dir / USER_CONFIG_FILE
    path.write_text("mine\n")
    config_dir.chmod(0o500)
    try:
        with pytest.raises(ConfigExists):
            init_user_config(config_dir, "keep")
    finally:
        config_dir.chmod(0o700)
    assert path.read_text() == "mine\n"
