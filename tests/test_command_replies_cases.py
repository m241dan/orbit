import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.domain.command_endings import CommandExited, CommandRun, CommandTimes
from orbit.agent.domain.command_places import CommandRequest, word_command_answer
from orbit.protocol.command_replies import word_exit_status

READS = ["web/src/link/*.cases.json"]
CASES: dict[str, list[dict[str, Any]]] = json.loads(
    (
        Path(__file__).parent.parent / "web" / "src" / "link" / "command_replies.cases.json"
    ).read_text()
)
NO_TIME = timedelta()
TIMES = CommandTimes(NO_TIME, NO_TIME, NO_TIME)
REQUEST = CommandRequest("make test", timedelta(minutes=10))


@pytest.mark.parametrize("case", CASES["exit_statuses"])
def test_an_exited_commands_answer_opens_as_the_shared_cases_say(case: dict[str, Any]) -> None:
    run = CommandRun(CommandExited(case["status"], case["output"]), TIMES, None)

    assert word_command_answer(run, REQUEST, "granted").text.startswith(case["opening"])


@pytest.mark.parametrize("case", CASES["exit_statuses"])
def test_each_shared_opening_starts_with_the_protocols_exit_status(case: dict[str, Any]) -> None:
    assert case["opening"].startswith(word_exit_status(case["status"]))


def test_the_cases_cover_success_failure_and_a_missing_program() -> None:
    statuses = {case["status"] for case in CASES["exit_statuses"]}

    assert {0, 2, 127} <= statuses
