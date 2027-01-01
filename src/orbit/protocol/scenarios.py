from typing import Final

from orbit.protocol.names import (
    DRAFT_SCENARIO,
    RETIRED_SCENARIO,
    ScenarioApprovalName,
    ScenarioStatusName,
)

SCENARIO_PREFIX: Final = "S"
STUCK_RUNS: Final = 3


def is_waiting_for_approval(approval: ScenarioApprovalName, status: ScenarioStatusName) -> bool:
    return approval == DRAFT_SCENARIO and status != RETIRED_SCENARIO


def name_scenario(scenario_id: int) -> str:
    return f"{SCENARIO_PREFIX}{scenario_id}"


def parse_scenario_name(name: str) -> int | None:
    number = name.removeprefix(SCENARIO_PREFIX)
    if number == name or not number.isascii() or not number.isdigit():
        return None
    return int(number)
