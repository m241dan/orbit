import pytest

from orbit.headless.exchange_progress import Failed
from orbit.protocol import Hello
from orbit.protocol.commands import MAX_SCENARIO_ANSWER_CHARACTERS
from tests.driving_script import Driven

OUT_OF_BOUNDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("answer", "project", "3", ""), "An answer holds 1 to 2000 characters, not 0."),
    (
        ("answer", "project", "3", "a" * (MAX_SCENARIO_ANSWER_CHARACTERS + 1)),
        "An answer holds 1 to 2000 characters, not 2001.",
    ),
    (("answer", "project", "0", "yes"), "There is no scenario 0: they count from 1."),
    (("decide", "project", "scenario", "0", "allow"), "There is no scenario 0: they count from 1."),
    (("retire", "project", "0"), "There is no scenario 0: they count from 1."),
    (
        ("decide", "project", "tool-call", "0", "deny"),
        "There is no tool-call 0: they count from 1.",
    ),
    (
        ("decide", "project", "consultation", "-1", "allow"),
        "There is no consultation -1: they count from 1.",
    ),
)


@pytest.mark.parametrize(
    ("argv", "said"), OUT_OF_BOUNDS, ids=[" ".join(argv)[:40] for argv, _ in OUT_OF_BOUNDS]
)
async def test_an_out_of_bounds_answer_or_decision_fails_sending_nothing(
    argv: tuple[str, ...], said: str
) -> None:
    driven = Driven()
    assert await driven.run(*argv) == Failed(said)
    assert [type(sent) for sent in driven.connection.commands] == [Hello]
