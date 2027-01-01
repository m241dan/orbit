from typing import Final

from orbit.protocol.names import (
    DRAFT_SCENARIO,
    RETIRED_SCENARIO,
    ScenarioApprovalName,
    ScenarioStatusName,
)

SCENARIO_PREFIX: Final = "S"
STUCK_RUNS: Final = 3


ScenarioStepKind = str

PROPOSED_STEP: Final = "proposed"
EDITED_STEP: Final = "edited"
APPROVED_STEP: Final = "approved"
WRITTEN_STEP: Final = "written"
RAN_STEP: Final = "ran"
JUDGED_STEP: Final = "judged"
ASKED_STEP: Final = "asked"
ANSWERED_STEP: Final = "answered"
FIX_QUEUED_STEP: Final = "fix_queued"
REWRITE_QUEUED_STEP: Final = "rewrite_queued"
STOPPED_STEP: Final = "stopped"
RETIRED_STEP: Final = "retired"


ScenarioRunResultName = str

PASSED_RESULT: Final = "passed"
FAILED_RESULT: Final = "failed"
UNRECORDED_RESULT: Final = "unrecorded"


def is_waiting_for_approval(approval: ScenarioApprovalName, status: ScenarioStatusName) -> bool:
    return approval == DRAFT_SCENARIO and status != RETIRED_SCENARIO


def name_scenario(scenario_id: int) -> str:
    return f"{SCENARIO_PREFIX}{scenario_id}"


def parse_scenario_name(name: str) -> int | None:
    number = name.removeprefix(SCENARIO_PREFIX)
    if number == name or not number.isascii() or not number.isdigit():
        return None
    return int(number)
