import json
from pathlib import Path
from typing import Any

import pytest

from orbit.protocol.scenarios import is_waiting_for_approval, name_scenario, parse_scenario_name

READS = ["web/src/link/*.cases.json"]
CASES: dict[str, list[dict[str, Any]]] = json.loads(
    (Path(__file__).parent.parent / "web" / "src" / "link" / "scenarios.cases.json").read_text()
)


@pytest.mark.parametrize("case", CASES["waiting_for_approval"])
def test_only_a_draft_title_not_retired_waits_for_approval(case: dict[str, Any]) -> None:
    assert is_waiting_for_approval(case["approval"], case["status"]) is case["waits"]


def test_the_cases_cover_a_waiting_draft_and_each_kind_that_does_not_wait() -> None:
    kinds = {(c["approval"], c["status"], c["waits"]) for c in CASES["waiting_for_approval"]}
    assert {
        ("draft", "waiting", True),
        ("approved", "waiting", False),
        ("approved", "retired", False),
        ("draft", "retired", False),
    } <= kinds


@pytest.mark.parametrize("case", CASES["names"])
def test_a_scenario_is_named_by_the_prefix_and_its_id(case: dict[str, Any]) -> None:
    assert name_scenario(case["scenario_id"]) == case["name"]


@pytest.mark.parametrize("case", CASES["names"])
def test_a_scenario_name_gives_back_its_id(case: dict[str, Any]) -> None:
    assert parse_scenario_name(case["name"]) == case["scenario_id"]
