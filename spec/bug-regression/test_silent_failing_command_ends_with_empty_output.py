from orbit.agent.domain.command_endings import CommandExited, end_command
from orbit.agent.domain.verification import classify_step_exit


def test_a_command_that_exits_one_without_printing_ends_with_empty_output() -> None:
    assert end_command(classify_step_exit(1, "")) == CommandExited(1, "")
