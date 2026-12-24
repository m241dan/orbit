import json
from pathlib import Path
from typing import Any


def read_calls(scenario_path: Path) -> list[list[str]]:
    path = Path(f"{scenario_path}.calls")
    if not path.exists():
        return []
    return [json.loads(line)["argv"] for line in path.read_text().splitlines()]


def read_builds(scenario_path: Path) -> list[dict[str, Any]]:
    path = Path(f"{scenario_path}.calls")
    records = [json.loads(line) for line in path.read_text().splitlines()]
    return [record for record in records if record["argv"][0] == "build"]
