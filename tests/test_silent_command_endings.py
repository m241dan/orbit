import signal

import pytest

from orbit.agent.domain.command_endings import (
    CommandEnding,
    CommandExited,
    CommandKilledForMemory,
    end_command,
)
from orbit.agent.domain.verification import classify_step_exit


@pytest.mark.parametrize(
    ("returncode", "text", "ending"),
    [
        (1, "", CommandExited(1, "")),
        (2, "\n", CommandExited(2, "\n")),
        (-signal.SIGKILL, "", CommandKilledForMemory("")),
        (-signal.SIGKILL, " \n", CommandKilledForMemory(" \n")),
    ],
)
def test_a_silent_command_ends_with_only_what_it_printed(
    returncode: int, text: str, ending: CommandEnding
) -> None:
    assert end_command(classify_step_exit(returncode, text)) == ending
