import pytest

from orbit.agent.domain.command_endings import (
    CommandEnding,
    CommandExited,
    CommandKilledForMemory,
    CommandTimedOut,
    CommandUnstarted,
    build_command_step,
    choose_command_mode,
    end_command,
    find_command_output,
)
from orbit.agent.domain.containers import BindMount, MountMode
from orbit.agent.domain.verification import StepFailed, StepKilled, StepOutcome, StepPassed

CHECKOUT = "/state/checkouts/w1/coder"


def test_a_commands_step_runs_its_line_with_sh_c() -> None:
    assert build_command_step("make && echo ok").command == ("sh", "-c", "make && echo ok")


@pytest.mark.parametrize(
    ("outcome", "ending"),
    [
        (StepPassed("built\n"), CommandExited(0, "built\n")),
        (StepFailed("broke\n", exit_status=1), CommandExited(1, "broke\n")),
        (StepKilled("half\n"), CommandKilledForMemory("half\n")),
        (StepFailed("sh: not found"), CommandUnstarted("sh: not found")),
    ],
)
def test_a_command_ends_as_its_step_came_out(outcome: StepOutcome, ending: CommandEnding) -> None:
    assert end_command(outcome) == ending


@pytest.mark.parametrize(
    ("ending", "output"),
    [
        (CommandExited(3, "out"), "out"),
        (CommandKilledForMemory("half"), "half"),
        (CommandTimedOut("slow"), "slow"),
        (CommandUnstarted("no image"), None),
    ],
)
def test_only_a_command_that_started_has_output(ending: CommandEnding, output: str | None) -> None:
    assert find_command_output(ending) == output


@pytest.mark.parametrize(
    ("binds", "mode"),
    [
        ((BindMount(CHECKOUT, CHECKOUT, "writable"),), "writable"),
        ((BindMount(CHECKOUT, CHECKOUT, "read-only"),), "read-only"),
        ((BindMount("/elsewhere", CHECKOUT, "read-only"),), "read-only"),
        ((BindMount("/state/checkouts/w1/other", "/work", "writable"),), "read-only"),
        ((), "read-only"),
    ],
)
def test_a_commands_checkout_is_writable_only_when_the_runs_own_bind_of_it_is(
    binds: tuple[BindMount, ...], mode: MountMode
) -> None:
    assert choose_command_mode(binds, CHECKOUT) == mode
