from collections.abc import Sequence
from pathlib import Path
from shutil import rmtree

import pytest

PHASE_OUTCOMES = pytest.StashKey[list[bool]]()

KEEP_FAILED = "failed"


def is_kept(retention_policy: str, phase_outcomes: Sequence[bool]) -> bool:
    return retention_policy != KEEP_FAILED or not phase_outcomes or not all(phase_outcomes)


def clear_tmp_path(path: Path, retention_policy: str, phase_outcomes: Sequence[bool]) -> None:
    """Delete ``path`` when ``retention_policy`` keeps only failed tests' folders and every
    phase in ``phase_outcomes`` passed, keeping it when no phase was recorded; a file a leaked
    process holds or can't be removed stays."""
    if not is_kept(retention_policy, phase_outcomes):
        rmtree(path, ignore_errors=True)
