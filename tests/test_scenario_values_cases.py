import json
from pathlib import Path
from typing import Any

from orbit.protocol.commands import MAX_SCENARIO_ANSWER_CHARACTERS
from orbit.protocol.names import (
    APPROVED_SCENARIO,
    DISPUTED_SCENARIO,
    DRAFT_SCENARIO,
    FAILING_SCENARIO,
    PASSING_SCENARIO,
    RETIRED_SCENARIO,
    WAITING_SCENARIO,
)
from orbit.protocol.scenarios import SCENARIO_PREFIX, STUCK_RUNS

READS = ["web/src/link/scenarios.cases.json"]
CASES: dict[str, Any] = json.loads(
    (Path(__file__).parent.parent / "web" / "src" / "link" / "scenarios.cases.json").read_text()
)


def test_the_cases_hold_every_protocol_scenario_value_the_web_app_exports() -> None:
    assert CASES.get("values") == {
        "DRAFT_SCENARIO": DRAFT_SCENARIO,
        "APPROVED_SCENARIO": APPROVED_SCENARIO,
        "WAITING_SCENARIO": WAITING_SCENARIO,
        "FAILING_SCENARIO": FAILING_SCENARIO,
        "PASSING_SCENARIO": PASSING_SCENARIO,
        "DISPUTED_SCENARIO": DISPUTED_SCENARIO,
        "RETIRED_SCENARIO": RETIRED_SCENARIO,
        "SCENARIO_PREFIX": SCENARIO_PREFIX,
        "MAX_ANSWER_CHARACTERS": MAX_SCENARIO_ANSWER_CHARACTERS,
        "STUCK_RUNS": STUCK_RUNS,
    }
