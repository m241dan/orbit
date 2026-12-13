"""The rules telling a verification step that failed for want of a program from one that failed
otherwise, and what a coder lacking it is taken to ask the habitat for."""

import pytest

from orbit.agent.domain.habitat_waits import (
    REASON_LIMIT,
    HabitatNeed,
    MissingTool,
    is_missing_tool,
    make_tool_need,
    word_tool_reply,
)
from orbit.agent.domain.verification import StepFailed, VerificationStep

BUILD = VerificationStep(name="Build", command=("make", "all"))


@pytest.mark.parametrize(
    ("failed", "program"),
    [
        (StepFailed("sh: 1: protoc: not found\n", 127), "protoc"),
        (StepFailed("bash: cargo: command not found\n", 1), "cargo"),
        (StepFailed("AssertionError: user not found\n", 1), None),
        (StepFailed("error: bad flag\n", 2), None),
        (StepFailed("Could not start 'make': no such program."), "make"),
        (StepFailed("No output; exit status 127.", 127), "make"),
        (StepFailed("/bin/bash: line 3: go: command not found\nmake: *** Error 127\n", 2), "go"),
        (StepFailed("zsh: command not found: node\n", 1), "node"),
        (StepFailed("/bin/sh: ./gen.sh: No such file or directory\n", 1), "./gen.sh"),
        (StepFailed("make: not found\n", 1), "make"),
        (StepFailed("cargo: not found\n", 1), None),
        (StepFailed("Could not start 'make' in .: Permission denied."), None),
        (StepFailed("Could not start 'make': no such program.", 1), None),
        (StepFailed("", None), None),
    ],
)
def test_a_failed_step_names_the_program_it_lacked_or_none(
    failed: StepFailed, program: str | None
) -> None:
    assert is_missing_tool(failed, BUILD.command) == program


def test_a_step_without_a_command_exiting_127_names_no_program() -> None:
    assert is_missing_tool(StepFailed("", 127), ()) is None


def test_the_latest_line_naming_a_missing_program_wins() -> None:
    failed = StepFailed("sh: 1: protoc: not found\nsh: 1: buf: not found\n", 127)

    assert is_missing_tool(failed, BUILD.command) == "buf"


def test_a_missing_program_is_asked_for_naming_its_step_with_the_last_lines_as_reason() -> None:
    output = "".join(f"line {number}\n" for number in range(12)) + "sh: 1: protoc: not found\n"

    need = make_tool_need(MissingTool(BUILD, "protoc", output))

    lines = "\n".join([*(f"line {number}" for number in range(3, 12)), "sh: 1: protoc: not found"])
    assert need == HabitatNeed(("the program protoc, used by Build",), lines)


def test_a_missing_programs_long_output_is_cut_to_the_reason_limit() -> None:
    need = make_tool_need(MissingTool(BUILD, "protoc", "x" * (REASON_LIMIT * 2)))

    assert len(need.reason) == REASON_LIMIT


def test_a_coder_lacking_a_program_is_told_the_run_waits_for_the_habitat() -> None:
    reply = word_tool_reply(MissingTool(BUILD, "protoc", "sh: 1: protoc: not found"))

    assert reply.startswith("Verification failed at 'Build': the habitat lacks the program protoc.")
    assert reply.endswith("End your turn now.")
