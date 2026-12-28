import tomllib
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def read_mypy_files() -> list[str]:
    settings = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    return list(settings["tool"]["mypy"]["files"])


def test_strict_mypy_checks_the_benchmarks_so_a_stale_one_fails_its_breaking_change() -> None:
    assert Path(PYPROJECT.parent / "benchmarks").is_dir()
    assert "benchmarks" in read_mypy_files()
