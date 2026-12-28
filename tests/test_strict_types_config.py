import tomllib
from pathlib import Path

READS = ["pyproject.toml"]
PYPROJECT = Path(__file__).parent.parent / "pyproject.toml"


def test_strict_mypy_checks_the_benchmarks_so_a_change_that_breaks_one_fails_its_checks() -> None:
    config = tomllib.loads(PYPROJECT.read_text())
    checked: list[str] = config["tool"]["mypy"]["files"]
    assert "benchmarks" in checked
