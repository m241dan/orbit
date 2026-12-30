import json
from dataclasses import replace
from pathlib import Path

import pytest

from tests.mutation_fakes import (
    PYPROJECT,
    Killed,
    StopAtRun,
    commit_all,
    make_project,
    make_tree,
    write_files,
)
from tools.mutation_round import MUTANTS_FOLDER, REAL_PORTS, load_progress, main

PLANTED_PATH = "src/orbit/agent/domain/planted.py"
PLANTED = (
    "def is_adult(age: int) -> bool:\n"
    "    return age >= 18\n"
    "\n"
    "\n"
    "def double(value: int) -> int:\n"
    "    return value * 2\n"
)
PLANTED_TESTS = (
    "from orbit.agent.domain.planted import double, is_adult\n"
    "\n"
    "\n"
    "def test_double() -> None:\n"
    "    assert double(3) == 6\n"
    "\n"
    "\n"
    "def test_adult() -> None:\n"
    "    assert is_adult(30)\n"
    "    assert not is_adult(3)\n"
)
HELPED_TESTS = (
    "from orbit.agent.domain.planted import double, is_adult\n"
    "from tools.ages import pick_age\n"
    "\n"
    "\n"
    "def test_double() -> None:\n"
    "    assert double(3) == 6\n"
    "\n"
    "\n"
    "def test_adult() -> None:\n"
    "    assert is_adult(pick_age())\n"
    "    assert not is_adult(3)\n"
)
GAP_CLOSED = PLANTED_TESTS + "    assert is_adult(18)\n"
TITLE = "Untested: orbit.agent.domain.planted.is_adult >= became >"
ENVIRON = {"ORBIT_BACKGROUND_SECONDS": "600"}
PLANTED_IMPORTS = {"tests.test_planted": frozenset({"orbit.agent.domain.planted"})}
PORTS = replace(REAL_PORTS, read_tree=lambda root: make_tree(PLANTED_IMPORTS))
HELPED_PORTS = replace(
    REAL_PORTS,
    read_tree=lambda root: make_tree(
        PLANTED_IMPORTS, {"tests.test_planted": frozenset({"orbit", "tools"})}
    ),
)


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    return make_project(
        tmp_path / "sample",
        {
            PLANTED_PATH: PLANTED,
            "tests/test_planted.py": PLANTED_TESTS,
            "pyproject.toml": '[project]\nname = "sample"\nversion = "0"\n\n' + PYPROJECT,
        },
    )


def read_titles(kept: Path) -> list[str]:
    return [file.read_text().split("\n", 1)[0] for file in (kept / "findings").glob("*.md")]


def read_durations(kept: Path) -> dict[str, float]:
    results = kept / "mutation" / MUTANTS_FOLDER / f"{PLANTED_PATH}.meta"
    durations: dict[str, float] = json.loads(results.read_text())["durations_by_key"]
    return durations


def test_a_real_round_finds_the_planted_gap_and_deletes_it_once_a_test_closes_it(
    sample: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    assert main([str(kept)], ENVIRON, sample, PORTS) == 0
    assert read_titles(kept) == [TITLE]
    write_files(sample, {"tests/test_planted.py": GAP_CLOSED})
    commit_all(sample, "test the gap")
    assert main([str(kept)], ENVIRON, sample, PORTS) == 0
    assert read_titles(kept) == []


def test_a_real_round_killed_partway_carries_on_from_its_saved_results(
    sample: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "kept"
    with pytest.raises(Killed):
        main([str(kept)], ENVIRON, sample, replace(PORTS, run=StopAtRun(PORTS.run, stop=3)))
    survivors = load_progress(kept / "mutation").survivors
    assert {survivor.runs for survivor in survivors.values()} == {2}
    durations = read_durations(kept)
    carrying_on = StopAtRun(PORTS.run)
    assert main([str(kept)], ENVIRON, sample, replace(PORTS, run=carrying_on)) == 0
    assert carrying_on.run_count == 2
    assert read_titles(kept) == [TITLE]
    killed = {name for name in durations if "double" in name}
    assert {name: read_durations(kept)[name] for name in killed} == {
        name: durations[name] for name in killed
    }


def test_a_real_round_whose_test_imports_a_top_level_package_reports_the_planted_gap(
    sample: Path, tmp_path: Path
) -> None:
    write_files(
        sample,
        {
            "tools/__init__.py": "",
            "tools/ages.py": "def pick_age() -> int:\n    return 30\n",
            "tests/test_planted.py": HELPED_TESTS,
        },
    )
    commit_all(sample, "test through a helper")
    kept = tmp_path / "kept"
    assert main([str(kept)], ENVIRON, sample, HELPED_PORTS) == 0
    assert read_titles(kept) == [TITLE]
