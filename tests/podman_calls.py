import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

FAKE_PODMAN = Path(__file__).parent / "fake_podman.py"


def write_scenario(directory: Path, scenario: Mapping[str, Any]) -> Path:
    scenario_path = directory / "scenario.json"
    scenario_path.write_text(json.dumps(scenario))
    return scenario_path


def fake_podman_command(scenario_path: Path) -> tuple[str, ...]:
    return (sys.executable, "-I", "-S", str(FAKE_PODMAN), str(scenario_path))


def read_records(scenario_path: Path) -> list[dict[str, Any]]:
    path = Path(f"{scenario_path}.calls")
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def read_calls(scenario_path: Path) -> list[list[str]]:
    return [record["argv"] for record in read_records(scenario_path)]


def read_builds(scenario_path: Path) -> list[dict[str, Any]]:
    return [record for record in read_records(scenario_path) if record["argv"][0] == "build"]
