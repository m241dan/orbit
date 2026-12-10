"""The versions of runtimes' executables: asking them, reading them from what they print,
comparing them, and what says one is too old."""

from datetime import timedelta
from pathlib import Path

import pytest

from orbit.agent.domain.runtimes import (
    MinimumVersion,
    Version,
    describe_outdated,
    format_version,
    is_older,
    parse_version,
    refuse_outdated,
)
from orbit.agent.external.runtimes import read_version
from tests.process_checks import ordinary_score


@pytest.mark.parametrize(
    ("output", "version"),
    [
        ("kiro-cli 2.32.0", (2, 32, 0)),
        ("2.40.1-beta", (2, 40, 1)),
        ("kiro-cli 2.32.0 (build 1.2.3)\n", (2, 32, 0)),
        ("", None),
        ("v", None),
        ("kiro-cli 2.32", None),
    ],
)
def test_a_version_is_the_first_major_minor_patch_printed(
    output: str, version: Version | None
) -> None:
    assert parse_version(output) == version


@pytest.mark.parametrize(
    ("version", "older"),
    [
        ((2, 20, 1), True),
        ((2, 31, 99), True),
        ((1, 99, 99), True),
        ((2, 32, 0), False),
        ((2, 32, 1), False),
        ((3, 1, 4), False),
    ],
)
def test_a_version_is_older_than_the_minimum_only_below_it(version: Version, older: bool) -> None:
    assert is_older(version, (2, 32, 0)) is older


def test_a_version_is_formatted_as_programs_print_it() -> None:
    assert format_version((2, 32, 0)) == "2.32.0"


def test_an_outdated_executable_names_the_roles_the_versions_and_what_to_do() -> None:
    required = MinimumVersion((2, 32, 0), "--version", "Update the Kiro CLI")
    assert describe_outdated("kiro", ("planner", "coder"), "kiro-cli", required, (2, 20, 1)) == (
        "Roles planner, coder use the runtime kiro, which needs kiro-cli 2.32.0 or later; you"
        " have 2.20.1. Update the Kiro CLI, or set those roles' runtime to one you have."
    )


KIRO_MINIMUM = MinimumVersion((2, 32, 0), "--version", "Update the Kiro CLI")


@pytest.mark.parametrize(
    ("output", "refusal"),
    [
        (None, None),
        ("kiro-cli (unknown build)", None),
        (
            "kiro-cli 2.20.1\n",
            "Roles planner, coder use the runtime kiro, which needs kiro-cli 2.32.0 or later; you"
            " have 2.20.1. Update the Kiro CLI, or set those roles' runtime to one you have.",
        ),
        ("kiro-cli 2.32.0\n", None),
        ("kiro-cli 2.33.0\n", None),
        ("kiro-cli 3.0.1\n", None),
    ],
)
def test_only_an_executable_printing_an_older_version_is_refused(
    output: str | None, refusal: str | None
) -> None:
    assert (
        refuse_outdated("kiro", ("planner", "coder"), "kiro-cli", KIRO_MINIMUM, output) == refusal
    )


def write_program(tmp_path: Path, script: str) -> str:
    """An executable in ``tmp_path`` running ``script``, a shell script's body."""
    program = tmp_path / "program"
    program.write_text(f"#!/bin/sh\n{script}\n")
    program.chmod(0o755)
    return str(program)


def test_an_executables_version_is_what_it_prints(tmp_path: Path) -> None:
    program = write_program(tmp_path, 'echo "kiro-cli $1"; echo noise >&2')
    assert read_version(program, "2.32.0") == "kiro-cli 2.32.0\n"


async def test_an_executables_version_is_read_inside_a_running_loop(tmp_path: Path) -> None:
    assert read_version(write_program(tmp_path, "echo 1.2.3"), "--version") == "1.2.3\n"


@pytest.mark.skipif(not Path("/proc/self/oom_score_adj").exists(), reason="Linux only")
def test_an_executable_asked_its_version_is_first_to_kill(tmp_path: Path) -> None:
    program = write_program(tmp_path, "cat /proc/self/oom_score_adj")
    with ordinary_score():
        version = read_version(program, "--version")
    assert version == "1000\n"


def test_an_executable_that_fails_tells_no_version(tmp_path: Path) -> None:
    assert read_version(write_program(tmp_path, "echo 1.2.3; exit 1"), "--version") is None


def test_an_executable_that_cant_be_run_tells_no_version(tmp_path: Path) -> None:
    assert read_version(str(tmp_path / "missing"), "--version") is None


def test_an_executable_that_doesnt_answer_in_time_tells_no_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("orbit.agent.external.runtimes.VERSION_WAIT", timedelta(seconds=0.1))
    assert read_version(write_program(tmp_path, "exec sleep 30"), "--version") is None
