import sys
from dataclasses import replace
from pathlib import Path

from hypothesis.database import DirectoryBasedExampleDatabase

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.fuzz_fakes import PASSING_CASE, FakeTools, PlannedRun
from tools.fuzz_round import REAL_PORTS, main

ENVIRON = {"ORBIT_BACKGROUND_SECONDS": "100", "PYTHONPATH": "/lib"}
GONE_KEY = b"tests/test_gone.py::test_removed_long_ago"
VALUE_BYTES = 16 * 1024 * 1024
VALUES = 8


def make_project(root: Path) -> Path:
    tests = root / "project" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_planted.py").write_text("from hypothesis import given\n")
    return root / "project"


def fill_examples_for_gone_test(examples: Path) -> DirectoryBasedExampleDatabase:
    database = DirectoryBasedExampleDatabase(examples)
    for index in range(VALUES):
        database.save(GONE_KEY, bytes([index]) * VALUE_BYTES)
    return database


def measure_bytes(folder: Path) -> int:
    return sum(file.stat().st_size for file in folder.rglob("*") if file.is_file())


def test_a_round_past_the_size_drops_the_saved_inputs_of_tests_that_are_gone(
    tmp_path: Path,
) -> None:
    root = make_project(tmp_path)
    kept = tmp_path / "kept"
    examples = kept / "fuzz" / "examples"
    fill_examples_for_gone_test(examples)
    tools = FakeTools([PlannedRun((PASSING_CASE,))])
    ports = replace(REAL_PORTS, run=tools, clock=tools.clock, python="python", hypothesis="hyp")

    assert main([str(kept)], ENVIRON, root, ports) == 75

    left = list(DirectoryBasedExampleDatabase(examples).fetch(GONE_KEY))
    assert (len(left), measure_bytes(examples) < VALUE_BYTES) == (0, True)
