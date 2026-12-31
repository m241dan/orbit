import re
from pathlib import Path

import pytest

from orbit.agent.application.ports import ChecksUnreadable
from orbit.agent.domain.checks import CONFIG_PATH, ConfiguredChecks, Setup
from orbit.agent.domain.skipped_settings import word_skipped
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet, VerificationStep
from orbit.agent.external.built_in_triggers import read_built_in_triggers
from orbit.agent.external.config_file import load_checks, read_checks

CONFIG = """\
[[verification.steps]]
name = "Lint"
command = ["ruff", "check"]

[[verification.steps]]
name = "Mutation"
command = ["mutmut", "run"]
set = "mutation"

[verification.sets.mutation]
holds_merges = true

[setup]
command = ["uv", "sync"]
watch = ["uv.lock"]

[triggers.mutation-nightly]
on = "commits"
every = 10
checks = "mutation"
"""

LINT = VerificationStep("Lint", ("ruff", "check"))
MUTATION = VerificationStep("Mutation", ("mutmut", "run"), "mutation")


def write(root: Path, text: str) -> Path:
    path = root / CONFIG_PATH
    path.parent.mkdir(parents=True)
    path.write_text(text)
    return path


def test_a_valid_file_gives_its_task_checks_sets_setup_and_triggers(
    tmp_path: Path, config_dir: Path
) -> None:
    write(tmp_path, CONFIG)
    nightly = Trigger(on="commits", every=10, checks="mutation")
    assert read_checks(str(tmp_path), config_dir) == ConfiguredChecks(
        task_checks=(LINT,),
        sets=(CheckSet("mutation", (MUTATION,), "holds_merges"),),
        setup=Setup(command=("uv", "sync"), watch=("uv.lock",)),
        triggers={**read_built_in_triggers(), "mutation-nightly": nightly},
    )


def test_a_hidden_sets_table_is_read_without_a_skip_warning(
    tmp_path: Path, config_dir: Path
) -> None:
    write(tmp_path, CONFIG.replace("holds_merges = true", "hidden = true"))
    checks = read_checks(str(tmp_path), config_dir)
    assert checks.sets == (CheckSet("mutation", (MUTATION,), "reports", "hidden"),)
    assert checks.skipped == ()


def test_a_reread_file_carries_a_sets_changed_background_switch(
    tmp_path: Path, config_dir: Path
) -> None:
    background = CONFIG.replace("holds_merges = true", "background = false").replace(
        '[triggers.mutation-nightly]\non = "commits"\nevery = 10\nchecks = "mutation"\n', ""
    )
    path = write(tmp_path, background)
    [before] = read_checks(str(tmp_path), config_dir).sets
    path.write_text(background.replace("background = false", "background = true"))
    [after] = read_checks(str(tmp_path), config_dir).sets
    assert (before.background, after.background) == ("off", "on")


def test_without_a_file_there_are_no_checks_but_the_built_in_triggers(
    tmp_path: Path, config_dir: Path
) -> None:
    assert read_checks(str(tmp_path), config_dir) == ConfiguredChecks(
        triggers=read_built_in_triggers()
    )


def test_an_invalid_file_is_unreadable_naming_it_and_the_problem(
    tmp_path: Path, config_dir: Path
) -> None:
    path = write(tmp_path, '[[verification.steps]]\nname = ""\ncommand = ["ruff"]\n')
    pattern = f"^{re.escape(str(path))}: .*step 1 has no name"
    with pytest.raises(ChecksUnreadable, match=pattern):
        read_checks(str(tmp_path), config_dir)


def test_a_file_that_is_not_toml_is_unreadable(tmp_path: Path, config_dir: Path) -> None:
    path = write(tmp_path, "fix_attempts = = 3\n")
    with pytest.raises(ChecksUnreadable, match=re.escape(str(path))):
        read_checks(str(tmp_path), config_dir)


def test_a_file_with_an_unknown_setting_gives_its_warning_among_the_checks(
    tmp_path: Path, config_dir: Path
) -> None:
    write(tmp_path, "colour = 1\n" + CONFIG)
    assert read_checks(str(tmp_path), config_dir).skipped == (word_skipped("colour"),)


HELPER = """\
[roles.helper]
instructions = "roles/helper.md"
lane = "helper"
workspace = "snapshot"
merge = false
verify = false
"""

HELPING = """
[triggers.helping]
on = "task_landed"
role = "helper"
prompt = "Help."
"""


def write_helper(config_dir: Path) -> None:
    (config_dir / "roles").mkdir(parents=True)
    (config_dir / "config.toml").write_text(HELPER)
    (config_dir / "roles" / "helper.md").write_text("You help.\n")


def test_loaded_text_gives_the_checks_read_from_the_file_over_the_user_config(
    tmp_path: Path, config_dir: Path
) -> None:
    write_helper(config_dir)
    root = tmp_path / "project"
    write(root, CONFIG + HELPING)
    loaded = load_checks(str(tmp_path / "unwritten"), CONFIG + HELPING, config_dir)
    assert "helping" in loaded.triggers
    assert loaded == read_checks(str(root), config_dir)


def test_loaded_text_carries_a_runs_runtime_as_the_read_file_does(
    tmp_path: Path, config_dir: Path
) -> None:
    root = tmp_path / "project"
    write(root, CONFIG)
    with pytest.raises(ChecksUnreadable) as read:
        read_checks(str(root), config_dir, "kiro")
    with pytest.raises(ChecksUnreadable) as loaded:
        load_checks(str(tmp_path / "unwritten"), CONFIG, config_dir, "kiro")
    assert str(loaded.value) == str(read.value)
    assert " with --runtime kiro: " in str(loaded.value)


@pytest.mark.parametrize(
    "text",
    ['[[verification.steps]]\nname = ""\ncommand = ["ruff"]\n', "fix_attempts = = 3\n"],
)
def test_invalid_loaded_text_is_unreadable_naming_the_roots_project_file(
    tmp_path: Path, config_dir: Path, text: str
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    with pytest.raises(ChecksUnreadable) as loaded:
        load_checks(str(root), text, config_dir)
    path = write(root, text)
    with pytest.raises(ChecksUnreadable) as read:
        read_checks(str(root), config_dir)
    assert str(loaded.value) == str(read.value)
    assert str(loaded.value).startswith(f"{path}: ")
