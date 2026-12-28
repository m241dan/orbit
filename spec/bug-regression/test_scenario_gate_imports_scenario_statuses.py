import re
from pathlib import Path

from orbit.protocol import (
    DISPUTED_SCENARIO,
    FAILING_SCENARIO,
    PASSING_SCENARIO,
    RETIRED_SCENARIO,
    WAITING_SCENARIO,
)

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "web" / "src" / "view" / "flow" / "scenarioGate.ts"
STATUSES = {
    WAITING_SCENARIO,
    FAILING_SCENARIO,
    PASSING_SCENARIO,
    DISPUTED_SCENARIO,
    RETIRED_SCENARIO,
}
TOP_LEVEL_CONST = re.compile(r"^(?:export\s+)?const\s+\w+[^=]*=(.*)$", re.MULTILINE)
STRING_LITERAL = re.compile(r"""["']([^"']*)["']""")


def find_declared_statuses(source: str) -> set[str]:
    return {
        literal
        for value in TOP_LEVEL_CONST.findall(source)
        for literal in STRING_LITERAL.findall(value)
        if literal in STATUSES
    }


def test_scenario_gate_declares_no_copy_of_the_protocol_scenario_statuses() -> None:
    source = GATE.read_text(encoding="utf-8")

    assert find_declared_statuses(source) == set()
    assert re.search(r"""from\s+["']\.\./\.\./link/scenarios["']""", source)
