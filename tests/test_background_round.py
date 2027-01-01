import sys
from datetime import timedelta
from pathlib import Path

import pytest

from orbit.agent.domain.background_findings import FINDINGS_FOLDER
from orbit.agent.domain.background_tests import BACKGROUND_SECONDS_VARIABLE
from tests.git_repo import git, repo
from tools.background_round import (
    BAD_BUDGET,
    BROKEN_EXIT,
    GitFailed,
    find_findings,
    find_sibling_command,
    read_git,
    run_entry,
    run_in,
)

__all__ = ["repo"]


def test_a_sibling_command_sits_beside_the_running_python() -> None:
    assert find_sibling_command("mutmut") == str(Path(sys.executable).parent / "mutmut")


def test_the_findings_sit_in_the_kept_folder_s_findings_folder(tmp_path: Path) -> None:
    assert find_findings(tmp_path) == tmp_path / FINDINGS_FOLDER


def word_started(started: tuple[Path, timedelta]) -> str:
    kept, budget = started
    return f"{kept.name} for {budget.total_seconds():.0f}s"


def find_started_exit(started: tuple[Path, timedelta]) -> int:
    return int(started[1].total_seconds())


def test_the_entry_starts_with_the_kept_folder_and_budget_and_exits_as_the_outcome_says(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run_entry(
        [str(tmp_path / "kept")],
        {BACKGROUND_SECONDS_VARIABLE: "42"},
        lambda kept, budget: (kept, budget),
        word_started,
        find_started_exit,
    )
    assert (code, capsys.readouterr().out) == (42, "kept for 42s\n")


@pytest.mark.parametrize("budget", [None, "", "ten", "0"])
def test_the_entry_with_a_bad_budget_breaks_without_starting(
    capsys: pytest.CaptureFixture[str], budget: str | None
) -> None:
    environ = {} if budget is None else {BACKGROUND_SECONDS_VARIABLE: budget}
    started: list[Path] = []
    code = run_entry([], environ, lambda kept, _: started.append(kept), lambda _: "", lambda _: 0)
    assert (code, started, capsys.readouterr().out) == (BROKEN_EXIT, [], f"{BAD_BUDGET}\n")


def test_a_command_runs_in_the_root_and_gives_its_exit_code(tmp_path: Path) -> None:
    command = [sys.executable, "-c", "open('ran', 'w'); raise SystemExit(4)"]
    assert run_in(tmp_path, command) == 4
    assert (tmp_path / "ran").exists()


def test_reading_git_gives_what_it_prints(repo: Path) -> None:
    assert read_git(repo, "rev-parse", "HEAD").strip() == git(repo, "rev-parse", "HEAD")


def test_a_failing_git_command_raises_with_its_first_line_of_refusal(repo: Path) -> None:
    with pytest.raises(GitFailed) as failure:
        read_git(repo, "rev-parse", "--verify", "no-such-ref")
    assert failure.value.first_line == "fatal: Needed a single revision"
    assert str(failure.value) == "git rev-parse failed: fatal: Needed a single revision"
