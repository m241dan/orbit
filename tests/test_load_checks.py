import os
import sys
from pathlib import Path

import pytest

from orbit.agent.application.ports import ChecksUnreadable
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.config_file import load_checks, read_checks

STEPS = """\
[[verification.steps]]
name = "Lint"
command = ["ruff", "check"]
"""

PROMPTED = (
    STEPS
    + """
[triggers.weekly]
on = "commits"
every = 10
role = "coder"
prompt = "p.md"
"""
)

LINT = VerificationStep("Lint", ("ruff", "check"))

_opened: list[str] = []


def _record_open(event: str, args: tuple[object, ...]) -> None:
    if event == "open" and isinstance(args[0], (str, os.PathLike)):
        _opened.append(os.path.realpath(os.fspath(args[0])))


sys.addaudithook(_record_open)


def make_checkout(tmp_path: Path) -> Path:
    root = tmp_path / "checkout"
    (root / CONFIG_PATH).parent.mkdir(parents=True)
    return root


def write_outside(tmp_path: Path) -> Path:
    outside = tmp_path / "outside.md"
    outside.write_text("a host file the coder should never reach\n")
    return outside


def list_opened_under(root: Path, text: str, config_dir: Path) -> list[str]:
    _opened.clear()
    load_checks(str(root), text, config_dir)
    top = os.path.realpath(root)
    return [path for path in _opened if path.startswith(f"{top}{os.sep}") or path == top]


def test_instructions_naming_a_file_outside_the_checkout_open_no_file_and_load_the_checks(
    tmp_path: Path, config_dir: Path
) -> None:
    root = make_checkout(tmp_path)
    outside = write_outside(tmp_path)
    text = STEPS + '[roles.reviewer]\ninstructions = "../../outside.md"\n'
    _opened.clear()

    checks = load_checks(str(root), text, config_dir)

    assert checks.task_checks == (LINT,)
    assert os.path.realpath(outside) not in _opened


def test_a_trigger_prompt_symlinked_outside_the_checkout_isnt_opened(
    tmp_path: Path, config_dir: Path
) -> None:
    root = make_checkout(tmp_path)
    outside = write_outside(tmp_path)
    (root / ".orbit" / "p.md").symlink_to(outside)
    _opened.clear()

    checks = load_checks(str(root), PROMPTED, config_dir)

    assert checks.task_checks == (LINT,)
    assert os.path.realpath(outside) not in _opened


def test_a_fifo_as_a_trigger_prompt_doesnt_block_loading(tmp_path: Path, config_dir: Path) -> None:
    root = make_checkout(tmp_path)
    os.mkfifo(root / ".orbit" / "p.md")

    assert list_opened_under(root, PROMPTED, config_dir) == []


def test_a_fifo_in_a_project_skill_doesnt_block_loading(tmp_path: Path, config_dir: Path) -> None:
    root = make_checkout(tmp_path)
    skill = root / ".orbit" / "skills" / "house"
    skill.mkdir(parents=True)
    os.mkfifo(skill / "SKILL.md")

    assert list_opened_under(root, STEPS, config_dir) == []


def test_the_work_config_gives_the_task_checks_the_landed_one_would(
    tmp_path: Path, config_dir: Path
) -> None:
    root = make_checkout(tmp_path)
    (root / CONFIG_PATH).write_text(STEPS)

    loaded = load_checks(str(root), STEPS, config_dir)

    assert loaded.task_checks == read_checks(str(root), config_dir).task_checks == (LINT,)


@pytest.mark.parametrize(
    "text",
    ["[[verification.steps]\n", '[[verification.steps]]\nname = "Lint"\n'],
    ids=["invalid TOML", "a step without a command"],
)
def test_an_invalid_work_config_is_unreadable(tmp_path: Path, config_dir: Path, text: str) -> None:
    root = make_checkout(tmp_path)

    with pytest.raises(ChecksUnreadable, match=r"config\.toml"):
        load_checks(str(root), text, config_dir)
