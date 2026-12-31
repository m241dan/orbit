from pathlib import Path

import pytest

from orbit.agent.application.ports import ChecksUnreadable
from orbit.agent.domain.checks import CONFIG_PATH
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


def make_checkout(tmp_path: Path) -> Path:
    root = tmp_path / "checkout"
    (root / CONFIG_PATH).parent.mkdir(parents=True)
    return root


def load_refusal(root: Path, text: str, config_dir: Path) -> str:
    with pytest.raises(ChecksUnreadable) as refusal:
        load_checks(str(root), text, config_dir)
    return str(refusal.value)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        (STEPS + '[roles.reviewer]\ninstructions = "missing.md"\n', "roles.reviewer.instructions"),
        (PROMPTED.replace("p.md", "gone.md"), "triggers.weekly.prompt"),
    ],
    ids=["instructions", "a trigger prompt"],
)
def test_a_missing_file_named_by_the_work_config_is_refused_as_read_checks_refuses_it(
    tmp_path: Path, config_dir: Path, text: str, key: str
) -> None:
    root = make_checkout(tmp_path)
    (root / CONFIG_PATH).write_text(text)
    with pytest.raises(ChecksUnreadable) as read:
        read_checks(str(root), config_dir)

    loaded = load_refusal(root, text, config_dir)

    assert key in loaded
    assert loaded == str(read.value)


@pytest.mark.parametrize(
    "path",
    ["src", "../outside"],
    ids=["missing", "escaping the checkout"],
)
def test_a_skill_mapping_whose_path_isnt_in_the_checkout_is_refused(
    tmp_path: Path, config_dir: Path, path: str
) -> None:
    root = make_checkout(tmp_path)
    text = STEPS + f'[[skills]]\npaths = ["{path}"]\nuse = ["python"]\n'

    assert "skills.1.paths" in load_refusal(root, text, config_dir)


def test_a_skill_mapping_symlinked_outside_the_checkout_is_refused(
    tmp_path: Path, config_dir: Path
) -> None:
    root = make_checkout(tmp_path)
    (tmp_path / "outside").mkdir()
    (root / "linked").symlink_to(tmp_path / "outside")
    text = STEPS + '[[skills]]\npaths = ["linked"]\nuse = ["python"]\n'

    assert "skills.1.paths" in load_refusal(root, text, config_dir)


def test_a_check_tmp_size_past_the_habitat_memory_is_refused(
    tmp_path: Path, config_dir: Path
) -> None:
    root = make_checkout(tmp_path)
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[habitats]\nmemory_mb = 4096\n")
    text = STEPS + "[habitat]\ncheck_tmp_mb = 4096\n"

    assert "habitat.check_tmp_mb" in load_refusal(root, text, config_dir)
