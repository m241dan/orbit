from datetime import timedelta

import pytest

from orbit.agent.domain.command_endings import (
    MAX_COMMAND_OUTPUT_BYTES,
    OUTPUT_END_BYTES,
    CommandEnding,
    CommandExited,
    CommandKilledForMemory,
    CommandRun,
    CommandTimedOut,
    CommandTimes,
    CommandUnstarted,
    FileEnds,
    OutputFile,
    build_command_step,
    build_redirected_command,
    choose_command_mode,
    count_output_bytes,
    end_command,
    fill_command_output,
    join_command_output,
)
from orbit.agent.domain.containers import BindMount, MountMode
from orbit.agent.domain.verification import StepFailed, StepKilled, StepOutcome, StepPassed

CHECKOUT = "/state/checkouts/w1/coder"


def test_a_commands_step_runs_exactly_its_line_with_sh_c() -> None:
    assert build_command_step("make && echo ok").command == ("sh", "-c", "make && echo ok")


def test_a_redirected_command_runs_the_command_with_its_output_written_to_its_file() -> None:
    assert build_redirected_command(("sh", "-c", "make"), "/tmp/orbit-output-1.txt") == (
        "sh",
        "-c",
        'output="$1"; shift; exec "$@" >"$output" 2>&1',
        "sh",
        "/tmp/orbit-output-1.txt",
        "sh",
        "-c",
        "make",
    )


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


def ends_of(output: bytes) -> FileEnds:
    head = output[:OUTPUT_END_BYTES]
    tail = output[max(len(head), len(output) - OUTPUT_END_BYTES) :]
    return FileEnds(head, tail, len(output))


@pytest.mark.parametrize(
    "output", [b"", b"hi\n", "caf\u00e9 ".encode() * 5000, b"x" * MAX_COMMAND_OUTPUT_BYTES]
)
def test_output_within_the_limit_is_read_whole(output: bytes) -> None:
    assert join_command_output(ends_of(output)) == output.decode()


def test_output_over_the_limit_keeps_both_ends_and_says_how_much_was_cut() -> None:
    output = b"HEAD" + b"x" * (5 * 1024 * 1024) + b"TAIL"

    text = join_command_output(ends_of(output))

    assert text.startswith("HEAD") and text.endswith("TAIL")
    assert "5 MB cut by orbit's run_command output limit" in text
    assert len(text.encode()) < MAX_COMMAND_OUTPUT_BYTES + 100


def test_output_that_isnt_utf8_is_read_with_replacement_characters() -> None:
    assert join_command_output(ends_of(b"a\xffb")) == "a\ufffdb"


@pytest.mark.parametrize(
    ("ending", "filled"),
    [
        (CommandExited(3, ""), CommandExited(3, "out")),
        (CommandKilledForMemory(""), CommandKilledForMemory("out")),
        (CommandTimedOut(""), CommandTimedOut("out")),
        (CommandUnstarted("no image"), CommandUnstarted("no image")),
    ],
)
def test_a_started_commands_output_is_read_from_its_files_ends(
    ending: CommandEnding, filled: CommandEnding
) -> None:
    assert fill_command_output(ending, ends_of(b"out")) == filled


def test_a_commands_own_output_is_cut_when_its_file_cant_be_read() -> None:
    output = "HEAD" + "x" * MAX_COMMAND_OUTPUT_BYTES + "TAIL"

    filled = fill_command_output(CommandExited(1, output), None)

    assert isinstance(filled, CommandExited)
    assert filled.output.startswith("HEAD") and filled.output.endswith("TAIL")
    assert len(filled.output.encode()) < MAX_COMMAND_OUTPUT_BYTES + 100


@pytest.mark.parametrize(
    ("output_file", "size"),
    [(OutputFile("/tmp/orbit-output-1.txt", 7_000_000), 7_000_000), (None, None)],
)
def test_a_commands_output_size_is_its_whole_files(
    output_file: OutputFile | None, size: int | None
) -> None:
    times = CommandTimes(timedelta(), timedelta(), timedelta())
    run = CommandRun(CommandExited(0, "cut"), times, output_file)

    assert count_output_bytes(run) == size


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
