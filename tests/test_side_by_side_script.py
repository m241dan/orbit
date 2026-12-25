import subprocess
from pathlib import Path

from orbit.agent.domain.habitat_waits import find_missing_program
from orbit.agent.domain.verification import StepFailed

READS = ["tools/side-by-side.sh"]
SCRIPT = str(Path(__file__).parent.parent / "tools" / "side-by-side.sh")


def run_together(*commands: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", SCRIPT, *commands],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
        timeout=20,
    )


def test_commands_that_pass_are_counted_without_their_output() -> None:
    done = run_together("echo one", "echo two")
    assert (done.returncode, done.stdout) == (0, "2 of 2 passed\n")


def test_every_failure_is_shown_with_its_command_and_output() -> None:
    done = run_together("echo fine", "echo bad; exit 1", "echo worse >&2; exit 2")
    assert done.returncode == 2
    assert done.stdout == (
        "1 of 3 passed\n\nfailed: echo bad; exit 1\nbad\n\nfailed: echo worse >&2; exit 2\nworse\n"
    )


def test_the_commands_run_at_the_same_time(tmp_path: Path) -> None:
    ours, theirs = tmp_path / "ours", tmp_path / "theirs"
    done = run_together(
        f"mkfifo {ours}; until [ -p {theirs} ]; do sleep 0.01; done; echo hi > {ours}",
        f"mkfifo {theirs}; until [ -p {ours} ]; do sleep 0.01; done; read line < {ours}",
    )
    assert done.returncode == 0


def test_a_killed_command_ends_the_script_as_killed() -> None:
    assert run_together("exit 1", "kill -9 $$").returncode == 137


def test_a_program_that_is_not_installed_is_named_as_missing() -> None:
    done = run_together("true", "no-such-program --flag")
    failed = StepFailed(done.stdout, exit_status=done.returncode)
    assert find_missing_program(failed, ("sh", "tools/side-by-side.sh")) == "no-such-program"
