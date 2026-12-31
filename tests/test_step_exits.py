import signal

import pytest

from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    classify_step_exit,
)


@pytest.mark.parametrize(
    ("returncode", "text", "outcome"),
    [
        (0, "all good\n", StepPassed("all good\n")),
        (0, "", StepPassed("")),
        (1, "3 failed\n", StepFailed("3 failed\n", 1)),
        (1, " \n\t", StepFailed("No output; exit status 1.", 1, printed=" \n\t")),
        (2, "", StepFailed("No output; exit status 2.", 2, printed="")),
        (-signal.SIGSEGV, "core dumped\n", StepFailed("core dumped\n", -signal.SIGSEGV)),
        (
            -signal.SIGTERM,
            "",
            StepFailed("No output; exit status -15.", -signal.SIGTERM, printed=""),
        ),
        (-signal.SIGKILL, "building\n", StepKilled("building\n")),
        (-signal.SIGKILL, "", StepKilled("No output; exit status -9.", "")),
    ],
)
def test_a_step_exit_comes_out_by_its_status_with_a_line_when_it_printed_nothing(
    returncode: int, text: str, outcome: StepOutcome
) -> None:
    assert classify_step_exit(returncode, text) == outcome
