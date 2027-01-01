import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from orbit.protocol.edits import edit_refusal
from orbit.protocol.models import ACTIVE_STATUSES, TaskState

READS = ["web/src/view/edits.*"]
CASES: dict[str, Any] = json.loads(
    (Path(__file__).parent.parent / "web" / "src" / "view" / "edits.cases.json").read_text()
)


def find_refusal(state: TaskState) -> dict[str, str] | None:
    refusal = edit_refusal(state)
    return None if refusal is None else asdict(refusal)


@pytest.mark.parametrize("case", CASES["refusals"], ids=lambda case: case["case"])
def test_edit_refusal_refuses_each_shared_state_as_the_web_app_does(case: dict[str, Any]) -> None:
    assert find_refusal(TaskState.model_validate(case["state"])) == case["refusal"]


def test_the_cases_hold_the_protocols_active_statuses_the_web_app_exports() -> None:
    assert sorted(CASES["active_statuses"]) == sorted(ACTIVE_STATUSES)


def test_the_cases_refuse_every_active_status_as_busy() -> None:
    busy = {
        case["state"]["status"]
        for case in CASES["refusals"]
        if case["refusal"] is not None and case["refusal"]["code"] == "busy"
    }

    assert busy == ACTIVE_STATUSES
