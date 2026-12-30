from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from tests.mutation_fakes import (
    ADULT_DIFF,
    ADULT_MUTANT,
    PYPROJECT,
    RULES,
    RULES_PATH,
    RULES_TREE,
    FakeMutmut,
    PlannedMutant,
    commit_all,
    make_project,
    make_tree,
    write_files,
)
from tools.mutation_round import Ports, main

ENVIRON = {"ORBIT_BACKGROUND_SECONDS": str(int(timedelta(minutes=30).total_seconds()))}

READING_TREE = replace(
    make_tree(
        {
            **RULES_TREE.imports,
            "tests.conftest": frozenset({"orbit.agent.domain.wiring"}),
        }
    ),
    reads={"tests.test_rules": ("web/src/link/*.cases.json", "tests/data/*.json")},
)
READ_FILES = {
    "web/src/link/rules.cases.json": "[]\n",
    "tests/data/ages.json": "[]\n",
    "src/orbit/agent/domain/wiring.py": "WIRED = 1\n",
    "tests/conftest.py": "",
}
CHANGE = "# changed\n"
CHANGES = {"pyproject.toml": PYPROJECT + CHANGE}


def run_reading_round(project: Path, mutmut: FakeMutmut, kept: Path) -> int:
    ports = Ports(run=mutmut, clock=mutmut.clock, read_tree=lambda root: READING_TREE, mutmut="mm")
    return main([str(kept)], ENVIRON, project, ports)


@pytest.mark.parametrize(
    ("path", "mutated"),
    [
        ("web/src/link/rules.cases.json", True),
        ("tests/data/ages.json", True),
        ("pyproject.toml", True),
        ("uv.lock", True),
        ("tests/conftest.py", True),
        ("src/orbit/agent/domain/wiring.py", False),
    ],
)
def test_a_commit_changing_what_the_tests_read_or_run_with_mutates_the_file_again(
    tmp_path: Path, path: str, mutated: bool
) -> None:
    project = make_project(tmp_path / "project", {RULES_PATH: RULES, **READ_FILES})
    mutmut = FakeMutmut(RULES_PATH, {ADULT_MUTANT: PlannedMutant(2, ADULT_DIFF, (1,))})
    run_reading_round(project, mutmut, tmp_path / "kept")
    write_files(project, {path: CHANGES.get(path, CHANGE)})
    commit_all(project, "change")
    assert run_reading_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.run_count == (2 if mutated else 1)
