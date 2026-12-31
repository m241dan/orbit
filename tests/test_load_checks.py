import os
from pathlib import Path

import pytest

from orbit.agent.application.ports import ChecksUnreadable
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.config_file import load_checks, read_checks
from tests.open_records import opened as _opened
from tests.open_records import record_opens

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


def make_checkout(tmp_path: Path) -> Path:
    root = tmp_path / "checkout"
    (root / CONFIG_PATH).parent.mkdir(parents=True)
    return root


def write_outside(tmp_path: Path) -> Path:
    outside = tmp_path / "outside.md"
    outside.write_text("a host file the coder should never reach\n")
    return outside


def list_opened_under(root: Path, text: str, config_dir: Path) -> list[str]:
    with record_opens():
        load_checks(str(root), text, config_dir)
    return filter_under(root)


def filter_under(root: Path) -> list[str]:
    top = os.path.realpath(root)
    return [path for path in _opened if path.startswith(f"{top}{os.sep}") or path == top]


def load_refusal(root: Path, text: str, config_dir: Path) -> str:
    with record_opens(), pytest.raises(ChecksUnreadable) as refusal:
        load_checks(str(root), text, config_dir)
    return str(refusal.value)


def test_instructions_naming_a_file_outside_the_checkout_open_no_file_and_are_refused(
    tmp_path: Path, config_dir: Path
) -> None:
    root = make_checkout(tmp_path)
    outside = write_outside(tmp_path)
    text = STEPS + '[roles.reviewer]\ninstructions = "../../outside.md"\n'

    refusal = load_refusal(root, text, config_dir)

    assert "roles.reviewer.instructions" in refusal
    assert os.path.realpath(outside) not in _opened


def test_instructions_outside_the_checkout_are_refused_alike_whether_or_not_they_exist(
    tmp_path: Path, config_dir: Path
) -> None:
    root = make_checkout(tmp_path)
    outside = write_outside(tmp_path)
    text = STEPS + '[roles.reviewer]\ninstructions = "../../outside.md"\n'
    present = load_refusal(root, text, config_dir)
    outside.unlink()

    assert load_refusal(root, text, config_dir) == present


def test_instructions_inside_the_checkout_load_the_checks_unopened(
    tmp_path: Path, config_dir: Path
) -> None:
    root = make_checkout(tmp_path)
    (root / ".orbit" / "review.md").write_text("Review carefully.\n")
    text = STEPS + '[roles.reviewer]\ninstructions = "review.md"\n'

    assert list_opened_under(root, text, config_dir) == []
    assert load_checks(str(root), text, config_dir).task_checks == (LINT,)


def test_a_trigger_prompt_symlinked_outside_the_checkout_is_refused_unopened(
    tmp_path: Path, config_dir: Path
) -> None:
    root = make_checkout(tmp_path)
    outside = write_outside(tmp_path)
    (root / ".orbit" / "p.md").symlink_to(outside)

    refusal = load_refusal(root, PROMPTED, config_dir)

    assert "triggers.weekly.prompt" in refusal
    assert os.path.realpath(outside) not in _opened


def test_a_fifo_as_a_trigger_prompt_is_refused_without_blocking(
    tmp_path: Path, config_dir: Path
) -> None:
    root = make_checkout(tmp_path)
    os.mkfifo(root / ".orbit" / "p.md")

    refusal = load_refusal(root, PROMPTED, config_dir)

    assert "isn't a regular file" in refusal
    assert filter_under(root) == []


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


def write_unrelated(tmp_path: Path) -> Path:
    unrelated = tmp_path / "unrelated.txt"
    unrelated.write_text("a file an unrelated test opens\n")
    return unrelated


def test_a_file_opened_inside_a_watched_block_is_recorded(tmp_path: Path) -> None:
    unrelated = write_unrelated(tmp_path)

    with record_opens():
        unrelated.read_text()

    assert _opened == [os.path.realpath(unrelated)]


def test_a_file_opened_after_a_watched_block_is_not_recorded(tmp_path: Path) -> None:
    unrelated = write_unrelated(tmp_path)
    with record_opens():
        pass

    unrelated.read_text()

    assert _opened == []


def test_a_watched_block_ending_in_an_error_stops_recording(tmp_path: Path) -> None:
    unrelated = write_unrelated(tmp_path)
    with pytest.raises(ValueError), record_opens():
        raise ValueError

    unrelated.read_text()

    assert _opened == []
