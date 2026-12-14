"""The rules telling a verification step that failed for want of a program from one that failed
otherwise, and what a coder lacking it is taken to ask the habitat for."""

import pytest

from orbit.agent.domain.habitat_waits import (
    NEED_LIMIT,
    REASON_LIMIT,
    HabitatNeed,
    MissingTool,
    find_missing_program,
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
        (StepFailed("Could not start 'make': no such program.", unstarted_program="make"), "make"),
        (StepFailed("Could not start 'make': no such program."), None),
        (StepFailed("No output; exit status 127.", 127), "make"),
        (StepFailed("/bin/bash: line 3: go: command not found\nmake: *** Error 127\n", 2), "go"),
        (StepFailed("zsh: command not found: node\n", 1), "node"),
        (StepFailed("/bin/sh: ./gen.sh: No such file or directory\n", 1), None),
        (StepFailed("/bin/sh: make: No such file or directory\n", 1), "make"),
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
    assert find_missing_program(failed, BUILD.command) == program


@pytest.mark.parametrize(
    ("failed", "command"),
    [
        (
            StepFailed("bash: line 1: build/report.txt: No such file or directory\n", 1),
            ("bash", "-c", "pytest > build/report.txt"),
        ),
        (
            StepFailed("bash: line 1: env.sh: No such file or directory\n", 1),
            ("bash", "-c", "source env.sh && pytest"),
        ),
        (
            StepFailed("bash: scripts/check.sh: No such file or directory\n", 127),
            ("bash", "scripts/check.sh"),
        ),
    ],
)
def test_a_shell_missing_a_file_other_than_the_program_names_no_program(
    failed: StepFailed, command: tuple[str, ...]
) -> None:
    assert find_missing_program(failed, command) is None


def test_a_step_that_could_not_start_for_want_of_its_program_names_it_whatever_it_printed() -> None:
    failed = StepFailed("something else entirely\n", unstarted_program="protoc")

    assert find_missing_program(failed, BUILD.command) == "protoc"


def test_a_shell_missing_the_steps_own_program_names_it() -> None:
    failed = StepFailed("bash: line 1: protoc: No such file or directory\n", 1)

    assert find_missing_program(failed, ("protoc", "--version")) == "protoc"


@pytest.mark.parametrize(
    "name",
    ["p" * 300, "pro\x1btoc"],
    ids=["too long", "control character"],
)
def test_a_shell_line_naming_an_unfit_program_names_no_program_from_it(name: str) -> None:
    failed = StepFailed(f"sh: 1: {name}: not found\nbash: {name}: command not found\n", 1)

    assert find_missing_program(failed, BUILD.command) is None


def test_a_shell_line_naming_an_unfit_program_falls_back_to_the_command_at_127() -> None:
    failed = StepFailed(f"sh: 1: {'p' * 300}: not found\n", 127)

    assert find_missing_program(failed, BUILD.command) == "make"


def test_a_missing_programs_need_is_cut_to_the_need_limit() -> None:
    step = VerificationStep(name="S" * NEED_LIMIT, command=("make",))

    need = make_tool_need(MissingTool(step, "p" * NEED_LIMIT, ""))

    assert [len(each) for each in need.needs] == [NEED_LIMIT]


def test_a_step_without_a_command_exiting_127_names_no_program() -> None:
    assert find_missing_program(StepFailed("", 127), ()) is None


def test_the_latest_line_naming_a_missing_program_wins() -> None:
    failed = StepFailed("sh: 1: protoc: not found\nsh: 1: buf: not found\n", 127)

    assert find_missing_program(failed, BUILD.command) == "buf"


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


@pytest.mark.parametrize(
    ("failed", "command"),
    [
        (StepFailed("sh: 1: ./gen.sh: not found\n", 127), ("sh", "-c", "./gen.sh")),
        (StepFailed("bash: scripts/gen.sh: command not found\n", 127), ("bash", "-c", "x")),
        (StepFailed("zsh: command not found: ./gen.sh\n", 127), ("zsh", "-c", "./gen.sh")),
        (
            StepFailed("sh: 1: /usr/local/bin/protoc: not found\n", 127),
            ("sh", "-c", "/usr/local/bin/protoc"),
        ),
    ],
)
def test_a_shell_not_finding_a_path_names_no_program_even_at_127(
    failed: StepFailed, command: tuple[str, ...]
) -> None:
    assert find_missing_program(failed, command) is None


@pytest.mark.parametrize("path", ["./gen.sh", "scripts/gen.sh", "/usr/local/bin/protoc"])
def test_a_step_that_could_not_start_a_path_names_no_program(path: str) -> None:
    failed = StepFailed(f"Could not start {path!r}: no such program.", unstarted_program=path)

    assert find_missing_program(failed, (path,)) is None


@pytest.mark.parametrize(
    "output",
    [
        "No output; exit status 127.",
        "./gen.sh: not found\n",
        "sh: ./gen.sh: No such file or directory\n",
    ],
)
def test_a_step_whose_program_is_a_path_names_no_program_from_its_own_word(output: str) -> None:
    assert find_missing_program(StepFailed(output, 127), ("./gen.sh",)) is None


def test_a_bare_name_not_found_after_a_path_not_found_is_the_program() -> None:
    failed = StepFailed("sh: 1: ./gen.sh: not found\nsh: 1: protoc: not found\n", 127)

    assert find_missing_program(failed, ("sh", "-c", "x")) == "protoc"
