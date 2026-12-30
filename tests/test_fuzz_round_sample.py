import os
import re
from dataclasses import replace
from pathlib import Path

import pytest

from tests.fuzz_fakes import StopAtCommand, is_fuzzing, is_testing
from tests.mutation_fakes import Killed, write_files
from tools.fuzz_round import REAL_PORTS, main

PLANTED = (
    "def halve(value: int) -> int:\n"
    "    if value % 7 == 3:\n"
    "        raise ValueError('planted')\n"
    "    return value // 2\n"
)
FIXED = "def halve(value: int) -> int:\n    return value // 2\n"
PLANTED_TESTS = (
    "from hypothesis import given, settings\n"
    "from hypothesis import strategies as st\n"
    "\n"
    "from planted import halve\n"
    "\n"
    "\n"
    "@settings(max_examples=1)\n"
    "@given(st.integers())\n"
    "def test_halve_never_raises(value: int) -> None:\n"
    "    assert halve(value) <= abs(value)\n"
)
SAMPLE_CONFIG = (
    '[project]\nname = "sample"\nversion = "0"\n\n'
    '[tool.pytest.ini_options]\npythonpath = ["."]\n'
    'asyncio_default_fixture_loop_scope = "function"\n'
)
TITLE = "Failing input: tests/test_planted.py::test_halve_never_raises"
EXAMPLE_LINE = re.compile(r"^@example\(value=-?\d[\d_]*\)$", re.MULTILINE)
ENVIRON = {**os.environ, "ORBIT_BACKGROUND_SECONDS": "15"}


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    root = tmp_path / "sample"
    write_files(
        root,
        {
            "planted.py": PLANTED,
            "tests/test_planted.py": PLANTED_TESTS,
            "pyproject.toml": SAMPLE_CONFIG,
        },
    )
    return root


def read_findings(kept: Path) -> list[str]:
    folder = kept / "findings"
    return [file.read_text() for file in folder.glob("*.md")] if folder.is_dir() else []


def stop_round(kept: Path, sample: Path, stop: StopAtCommand) -> None:
    with pytest.raises(Killed):
        main([str(kept)], ENVIRON, sample, replace(REAL_PORTS, run=stop))


def test_real_rounds_find_the_planted_bug_after_a_kill_and_delete_its_finding_once_fixed(
    sample: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    stop_round(kept, sample, StopAtCommand(REAL_PORTS.run, is_testing, stop=2))
    assert read_findings(kept) == []
    stop_round(kept, sample, StopAtCommand(REAL_PORTS.run, is_fuzzing))
    findings = read_findings(kept)
    assert [text.split("\n", 1)[0] for text in findings] == [TITLE]
    assert EXAMPLE_LINE.search(findings[0])
    write_files(sample, {"planted.py": FIXED})
    stop_round(kept, sample, StopAtCommand(REAL_PORTS.run, is_fuzzing))
    assert read_findings(kept) == []
