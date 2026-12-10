"""Running git, against real throwaway git repositories."""

from pathlib import Path

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.domain.prerequisites import GIT_MISSING_HINT
from orbit.agent.external.git import GitResult, GitUnavailable, git, git_sync
from tests.process_checks import ordinary_score


def test_a_result_is_ok_only_when_git_exits_zero() -> None:
    assert GitResult(0, b"").ok
    assert not GitResult(1, b"").ok


def test_a_results_text_is_decoded_and_stripped() -> None:
    assert GitResult(0, b"  main\xff\n").text == "main�"


def test_a_results_message_is_what_it_printed_to_stderr_then_stdout() -> None:
    assert GitResult(1, b" CONFLICT\n", b"error: \xff\n").message == "error: \ufffd\nCONFLICT"
    assert GitResult(1, b"", b"fatal: no\n").message == "fatal: no"
    assert GitResult(1, b"out of memory\n").message == "out of memory"


async def test_git_gives_what_it_exits_with_and_prints(repo: Path) -> None:
    result = await git(repo, "symbolic-ref", "--short", "HEAD")
    assert result == GitResult(0, b"main\n")


async def test_a_failing_command_gives_its_status_and_message_apart(repo: Path) -> None:
    result = await git(repo, "rev-parse", "--verify", "no-such-ref")
    assert result.status == 128 and result.output == b""
    assert result.message.startswith("fatal:")


async def test_a_warning_is_kept_apart_from_what_git_prints_to_stdout(repo: Path) -> None:
    git_sync(repo, "tag", "main")  # Now ``main`` is ambiguous, which git warns about.
    result = await git(repo, "rev-parse", "main")
    assert result.text == git_sync(repo, "rev-parse", "refs/heads/main").text
    assert "ambiguous" in result.errors.decode()


async def test_without_stderr_only_what_git_prints_to_stdout_is_given(repo: Path) -> None:
    assert await git(repo, "rev-parse", "--verify", "no-such-ref", stderr=False) == GitResult(
        128, b""
    )


def test_git_sync_gives_the_same_as_git(repo: Path) -> None:
    assert git_sync(repo, "symbolic-ref", "--short", "HEAD") == GitResult(0, b"main\n")
    assert git_sync(repo, "rev-parse", "--verify", "no-such-ref").message.startswith("fatal:")
    assert git_sync(repo, "rev-parse", "--verify", "no-such-ref").output == b""
    assert git_sync(repo, "rev-parse", "--verify", "no-such-ref", stderr=False) == GitResult(
        128, b""
    )


def set_inherited_config(monkeypatch: pytest.MonkeyPatch, **variables: str) -> None:
    """Give orbit's own environment a one-entry git config, ``orbit.layer``, with ``variables``."""
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "orbit.layer")
    for name, value in variables.items():
        monkeypatch.setenv(name, value)


async def test_env_is_set_over_orbits_own_environment(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_inherited_config(monkeypatch)
    result = await git(repo, "config", "--get", "orbit.layer", env={"GIT_CONFIG_VALUE_0": "passed"})
    assert result == GitResult(0, b"passed\n")


async def test_a_variable_in_env_wins_over_the_inherited_one(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_inherited_config(monkeypatch, GIT_CONFIG_VALUE_0="inherited")
    result = await git(repo, "config", "--get", "orbit.layer", env={"GIT_CONFIG_VALUE_0": "passed"})
    assert result == GitResult(0, b"passed\n")


async def test_without_env_git_runs_with_orbits_own_environment(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_inherited_config(monkeypatch, GIT_CONFIG_VALUE_0="inherited")
    assert await git(repo, "config", "--get", "orbit.layer") == GitResult(0, b"inherited\n")


@pytest.mark.skipif(not Path("/proc/self/oom_score_adj").exists(), reason="Linux only")
def test_git_sync_runs_git_first_to_kill(repo: Path) -> None:
    with ordinary_score():
        score = git_sync(repo, "-c", "alias.score=!cat /proc/self/oom_score_adj; true", "score")
    assert score == GitResult(0, b"1000\n")


async def test_a_missing_directory_makes_git_unavailable(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    message = f"^Could not start 'git': there's no directory {missing} to run it in.$"
    with pytest.raises(GitUnavailable, match=message):
        await git(missing, "status")
    with pytest.raises(GitUnavailable, match=message):
        git_sync(missing, "status")


async def test_a_missing_git_makes_git_unavailable_with_a_hint_to_install_it(
    monkeypatch: pytest.MonkeyPatch, repo: Path, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    message = f"Could not start 'git': no such program. {GIT_MISSING_HINT}"
    with pytest.raises(GitUnavailable) as unavailable:
        await git(repo, "status")
    assert str(unavailable.value) == message
    with pytest.raises(GitUnavailable) as unavailable_sync:
        git_sync(repo, "status")
    assert str(unavailable_sync.value) == message


async def test_a_missing_directory_without_git_says_so_without_the_hint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    missing = tmp_path / "missing"
    message = f"^Could not start 'git': there's no directory {missing} to run it in.$"
    with pytest.raises(GitUnavailable, match=message):
        await git(missing, "status")
    with pytest.raises(GitUnavailable, match=message):
        git_sync(missing, "status")


def test_git_unavailable_is_a_tree_failure() -> None:
    assert issubclass(GitUnavailable, TreeFailed)
