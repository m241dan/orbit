from orbit.protocol.names import (
    DRAFT_SCENARIO,
    RETIRED_SCENARIO,
    ScenarioApprovalName,
    ScenarioStatusName,
)


def is_waiting_for_approval(approval: ScenarioApprovalName, status: ScenarioStatusName) -> bool:
    return approval == DRAFT_SCENARIO and status != RETIRED_SCENARIO
