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


def test_a_real_round_finds_the_planted_bug_and_deletes_its_finding_once_it_is_fixed(
    sample: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    assert main([str(kept)], ENVIRON, sample, REAL_PORTS) == 75
    findings = read_findings(kept)
    assert [text.split("\n", 1)[0] for text in findings] == [TITLE]
    assert EXAMPLE_LINE.search(findings[0])
    write_files(sample, {"planted.py": FIXED})
    with pytest.raises(Killed):
        main(
            [str(kept)],
            ENVIRON,
            sample,
            replace(REAL_PORTS, run=StopAtCommand(REAL_PORTS.run, is_fuzzing)),
        )
    assert read_findings(kept) == []


def test_a_real_round_killed_partway_leaves_what_it_found_for_the_next_round_at_once(
    sample: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    before_last_run = StopAtCommand(REAL_PORTS.run, is_testing, stop=2)
    with pytest.raises(Killed):
        main([str(kept)], ENVIRON, sample, replace(REAL_PORTS, run=before_last_run))
    assert read_findings(kept) == []
    before_fuzzing = StopAtCommand(REAL_PORTS.run, is_fuzzing)
    with pytest.raises(Killed):
        main([str(kept)], ENVIRON, sample, replace(REAL_PORTS, run=before_fuzzing))
    findings = read_findings(kept)
    assert [text.split("\n", 1)[0] for text in findings] == [TITLE]
    assert EXAMPLE_LINE.search(findings[0])
