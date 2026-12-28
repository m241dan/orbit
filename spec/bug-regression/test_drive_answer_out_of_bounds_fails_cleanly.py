import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.headless.exchange_progress import Failed
from orbit.protocol import Hello
from orbit.protocol.commands import MAX_SCENARIO_ANSWER_CHARACTERS
from tests.driving_script import Driven


async def run_answer(*argv: str) -> object:
    driven = Driven()
    try:
        outcome: object = await driven.run(*argv)
    except ValidationError as error:
        outcome = error
    assert [type(sent) for sent in driven.connection.commands] == [Hello]
    return outcome


@pytest.mark.parametrize(
    "text", ["", "a" * (MAX_SCENARIO_ANSWER_CHARACTERS + 1)], ids=["empty", "over-long"]
)
async def test_an_out_of_bounds_answer_fails_naming_the_limit_rather_than_raising(
    text: str,
) -> None:
    outcome = await run_answer("answer", "project", "3", text)
    assert isinstance(outcome, Failed), f"the driver raised {type(outcome).__name__}"
    assert str(MAX_SCENARIO_ANSWER_CHARACTERS) in outcome.message
