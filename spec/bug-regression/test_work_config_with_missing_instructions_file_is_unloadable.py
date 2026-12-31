from pathlib import Path

import pytest

from orbit.agent.application.ports import ChecksUnreadable
from orbit.agent.external.config_file import load_checks, read_checks

TEXT = '[roles.reviewer]\ninstructions = "missing.md"\n'


def test_work_config_naming_a_missing_instructions_file_is_refused_as_read_checks_refuses_it(
    tmp_path: Path,
) -> None:
    root = tmp_path / "checkout"
    (root / ".orbit").mkdir(parents=True)
    (root / ".orbit" / "config.toml").write_text(TEXT)
    config_dir = tmp_path / "config"
    with pytest.raises(ChecksUnreadable):
        read_checks(str(root), config_dir)

    with pytest.raises(ChecksUnreadable):
        load_checks(str(root), TEXT, config_dir)
