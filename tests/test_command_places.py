from datetime import timedelta
from typing import Any

import pytest

from orbit.agent.domain.command_endings import (
    MAX_COMMAND_OUTPUT_BYTES,
    CommandEnding,
    CommandExited,
    CommandKilledForMemory,
    CommandRun,
    CommandTimedOut,
    CommandTimes,
    CommandUnstarted,
    OutputFile,
)
from orbit.agent.domain.command_places import (
    MAX_COMMAND_CHARACTERS,
    CommandAnswer,
    CommandPlace,
    CommandRequest,
    choose_command_place,
    choose_launch_level,
    choose_launch_tools,
    is_pod_workspace,
    read_command_request,
    word_command_answer,
    word_command_unanswered,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tools import RUN_COMMAND
from orbit.protocol import WorkspaceLevel

LISTED = ("w1", "w2")
NO_TIME = timedelta()
TIMES = CommandTimes(NO_TIME, NO_TIME, NO_TIME)
OUTPUT_FILE = OutputFile("/tmp/orbit-output-1.txt", 12)
REQUEST = CommandRequest("make test", timedelta(minutes=10))


@pytest.mark.parametrize(
    ("workspace_id", "pod_commands", "listed"),
    [
        ("w1", LISTED, True),
        ("w2", LISTED, True),
        ("w9", LISTED, False),
        ("w1", (), False),
        ("", (), False),
    ],
)
def test_a_workspace_runs_pod_commands_only_when_pod_commands_lists_it(
    workspace_id: str, pod_commands: tuple[str, ...], listed: bool
) -> None:
    assert is_pod_workspace(workspace_id, pod_commands) is listed


@pytest.mark.parametrize(
    ("level", "workspace_id", "place", "launched"),
    [
        ("none", "w1", "none", "none"),
        ("none", "w9", "none", "none"),
        ("read", "w1", "none", "read"),
        ("read", "w9", "none", "read"),
        ("write", "w1", "none", "write"),
        ("write", "w9", "none", "write"),
        ("shell", "w1", "pod", "write"),
        ("shell", "w2", "pod", "write"),
        ("shell", "w9", "shell", "shell"),
    ],
)
def test_a_level_runs_commands_in_a_pod_only_at_the_shell_level_in_a_listed_workspace(
    level: WorkspaceLevel, workspace_id: str, place: CommandPlace, launched: WorkspaceLevel
) -> None:
    chosen = choose_command_place(level, workspace_id, LISTED)

    assert chosen == place
    assert choose_launch_level(level, chosen) == launched


@pytest.mark.parametrize(
    ("place", "tools"),
    [
        ("none", ()),
        ("shell", ()),
        ("pod", (RUN_COMMAND,)),
        (None, ()),
    ],
)
def test_only_a_launch_running_commands_in_a_pod_is_granted_run_command(
    place: CommandPlace | None, tools: tuple[str, ...]
) -> None:
    assert choose_launch_tools(place) == tools


def test_no_workspace_runs_commands_in_a_pod_while_pod_commands_is_empty() -> None:
    assert choose_command_place("shell", "w1", ()) == "shell"


@pytest.mark.parametrize(
    ("arguments", "request_"),
    [
        ({"command": "echo hi"}, CommandRequest("echo hi", timedelta(minutes=10))),
        (
            {"command": "echo hi", "timeout_minutes": None},
            CommandRequest("echo hi", REQUEST.timeout),
        ),
        ({"command": "ls", "timeout_minutes": 1}, CommandRequest("ls", timedelta(minutes=1))),
        ({"command": "ls", "timeout_minutes": 25}, CommandRequest("ls", timedelta(minutes=25))),
    ],
)
def test_a_command_request_takes_its_line_and_a_timeout_of_ten_minutes_unless_given(
    arguments: dict[str, Any], request_: CommandRequest
) -> None:
    assert read_command_request(arguments) == request_


@pytest.mark.parametrize(
    "arguments",
    [{}, {"command": ""}, {"command": "  \n"}, {"command": 3}, {"command": ["ls"]}],
)
def test_a_command_request_without_a_command_line_is_refused(arguments: dict[str, Any]) -> None:
    assert read_command_request(arguments) == ArgumentsRefused(
        "command must be a shell command line."
    )


def test_a_command_line_longer_than_the_limit_is_refused() -> None:
    refused = read_command_request({"command": "x" * (MAX_COMMAND_CHARACTERS + 1)})

    assert refused == ArgumentsRefused(
        f"command must be at most {MAX_COMMAND_CHARACTERS} characters."
    )


@pytest.mark.parametrize("minutes", [0, 26, -1, 2.5, "10", True])
def test_a_timeout_outside_one_to_twenty_five_whole_minutes_is_refused(minutes: object) -> None:
    refused = read_command_request({"command": "ls", "timeout_minutes": minutes})

    assert refused == ArgumentsRefused("timeout_minutes must be a whole number from 1 to 25.")


def answer(ending: CommandEnding, output_file: OutputFile | None = OUTPUT_FILE) -> CommandAnswer:
    return word_command_answer(CommandRun(ending, TIMES, output_file), REQUEST, "granted")


def test_a_command_exiting_zero_answers_its_status_output_and_file() -> None:
    assert answer(CommandExited(0, "hi\n")) == CommandAnswer(
        "Exit status 0.\n\nhi\n\nThe whole output is in /tmp/orbit-output-1.txt.",
        is_error=False,
    )


def test_a_command_exiting_non_zero_is_an_error_with_its_status_and_output() -> None:
    answered = answer(CommandExited(2, "FAILED test_x\n"))

    assert answered.is_error
    assert answered.text.startswith("Exit status 2.\n\nFAILED test_x\n")


def test_a_command_printing_nothing_says_so() -> None:
    assert answer(CommandExited(0, ""), None) == CommandAnswer(
        "Exit status 0. It printed nothing.", is_error=False
    )


def test_an_answer_without_an_output_file_names_none() -> None:
    assert "/tmp" not in answer(CommandExited(0, "hi"), None).text


def test_output_the_run_cut_is_answered_as_it_is_with_the_whole_outputs_file() -> None:
    output = "HEAD" + "x" * MAX_COMMAND_OUTPUT_BYTES + "TAIL"

    text = answer(CommandExited(0, output)).text

    assert text == f"Exit status 0.\n\n{output}\n\nThe whole output is in /tmp/orbit-output-1.txt."


def test_a_command_killed_for_memory_says_so_and_names_memory_mb() -> None:
    answered = answer(CommandKilledForMemory("building\n"))

    assert answered.is_error
    assert answered.text.startswith("The command ran out of memory and was killed. Raise memory_mb")
    assert "building" in answered.text


def test_a_timed_out_command_says_it_didnt_finish_in_its_minutes() -> None:
    answered = answer(CommandTimedOut("slow\n"))

    assert answered.is_error
    assert answered.text.startswith(
        "The command didn't finish within 10 minutes and was stopped.\n\nslow"
    )


def test_an_unstarted_command_says_why() -> None:
    assert answer(CommandUnstarted("The habitat isn't proven yet."), None) == CommandAnswer(
        "The command couldn't start: The habitat isn't proven yet.", is_error=True
    )


@pytest.mark.parametrize(
    ("ending", "named"),
    [
        (CommandExited(127, "sh: 1: protoc: not found\n"), "The program protoc isn't"),
        (CommandExited(127, "weird\n"), "A program it runs isn't"),
        (CommandExited(1, "sh: protoc: command not found\n"), "The program protoc isn't"),
    ],
)
def test_a_missing_program_names_needs_habitat_for_a_role_granted_it(
    ending: CommandExited, named: str
) -> None:
    run = CommandRun(ending, TIMES, OUTPUT_FILE)
    granted = word_command_answer(run, REQUEST, "granted")
    withheld = word_command_answer(run, REQUEST, "withheld")

    assert f"{named} in the habitat; if the task needs it, ask for it with needs_habitat." in (
        granted.text
    )
    assert "needs_habitat" not in withheld.text
    assert granted.is_error and withheld.is_error


@pytest.mark.parametrize(
    "ending", [CommandExited(1, "assert 1 == 2\n"), CommandExited(0, "sh: x: not found\n")]
)
def test_a_command_with_no_missing_program_names_no_needs_habitat(ending: CommandExited) -> None:
    assert "needs_habitat" not in answer(ending).text


def test_a_command_unanswered_after_starting_says_it_was_still_running() -> None:
    assert word_command_unanswered("started") == CommandAnswer(
        "The command was still running after 28 minutes, so Orbit stopped it.", is_error=True
    )


def test_a_command_unanswered_before_starting_says_it_hadnt_started() -> None:
    answered = word_command_unanswered("unstarted")

    assert answered.is_error
    assert answered.text.startswith("The command hadn't started after 28 minutes")
