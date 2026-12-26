import sys
from pathlib import Path

import pytest

from tests.command_fakes import FakeRun
from tools.spec_checks import NO_SPEC_FOLDER, main, run_in

LINT = ["uv", "run", "python", "spec/lint/run.py"]
TESTS = ["uv", "run", "pytest", "spec/bug-regression"]
BOTH = (
    '[bug-regression]\ncommand = ["uv", "run", "pytest", "spec/bug-regression"]\n\n'
    '[lint]\ncommand = ["uv", "run", "python", "spec/lint/run.py"]\n'
)


def write_marker(root: Path, text: str | bytes) -> Path:
    marker = root / "spec" / "orbit.toml"
    marker.parent.mkdir()
    if isinstance(text, bytes):
        marker.write_bytes(text)
    else:
        marker.write_text(text)
    return root


def test_without_a_marker_it_says_there_is_nothing_to_run_and_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = FakeRun()
    assert main(tmp_path, run) == 0
    assert capsys.readouterr().out == f"{NO_SPEC_FOLDER}\n"
    assert run.commands == []


def test_a_marker_with_both_commands_runs_lint_then_the_tests(tmp_path: Path) -> None:
    run = FakeRun(0, 0)
    assert main(write_marker(tmp_path, BOTH), run) == 0
    assert run.commands == [LINT, TESTS]


def test_a_failing_lint_returns_its_status_without_running_the_tests(tmp_path: Path) -> None:
    run = FakeRun(3)
    assert main(write_marker(tmp_path, BOTH), run) == 3
    assert run.commands == [LINT]


def test_failing_tests_after_a_passing_lint_return_their_status(tmp_path: Path) -> None:
    run = FakeRun(0, 4)
    assert main(write_marker(tmp_path, BOTH), run) == 4


def test_each_command_is_named_before_it_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(write_marker(tmp_path, BOTH), FakeRun(0, 0))
    assert capsys.readouterr().out.splitlines() == [
        "Spec lint: uv run python spec/lint/run.py",
        "Spec tests: uv run pytest spec/bug-regression",
    ]


def test_a_marker_with_only_the_tests_runs_them_alone(tmp_path: Path) -> None:
    run = FakeRun(0)
    marker = '[bug-regression]\ncommand = ["uv", "run", "pytest", "spec/bug-regression"]\n'
    assert main(write_marker(tmp_path, marker), run) == 0
    assert run.commands == [TESTS]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("[lint\n", "orbit.toml isn't valid TOML"),
        ("[lint]\ncommand = []\n", "[lint] in orbit.toml must hold only command"),
        (b"\xff\xfe", "spec/orbit.toml isn't UTF-8."),
    ],
)
def test_a_malformed_marker_fails_saying_why_and_runs_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str | bytes, reason: str
) -> None:
    run = FakeRun()
    assert main(write_marker(tmp_path, text), run) == 1
    assert reason in capsys.readouterr().err
    assert run.commands == []


def test_a_command_runs_in_the_root_and_gives_its_exit_code(tmp_path: Path) -> None:
    command = [sys.executable, "-c", "open('ran', 'w'); raise SystemExit(2)"]
    assert run_in(tmp_path, command) == 2
    assert (tmp_path / "ran").exists()


def test_without_a_runner_the_commands_run_in_the_root(tmp_path: Path) -> None:
    marker = f'[lint]\ncommand = ["{sys.executable}", "-c", "open(\'ran\', \'w\')"]\n'
    assert main(write_marker(tmp_path, marker)) == 0
    assert (tmp_path / "ran").exists()
