import os
from pathlib import Path

import pytest
import typer
from typer.core import TyperCommand

from orbit.agent.external.run_file import RunFile
from orbit.cli.finding import (
    FoundControlPlane,
    Seeking,
    Targets,
    find_control_plane,
    word_no_serve,
)
from orbit.cli.joining import ClientFiles
from orbit.client import messages
from tests.server_fakes import URL


@pytest.fixture
def running(monkeypatch: pytest.MonkeyPatch, state: Path, token_file: Path) -> None:
    async def accepts(*args: object) -> bool:
        return True

    monkeypatch.setattr("orbit.cli.finding.accepts", accepts)
    RunFile(state).write(URL, os.getpid(), None)


def test_no_serve_for_a_command_taking_connect_or_remote_advises_them() -> None:
    assert word_no_serve("orbit web", Targets.LOCAL_OR_NAMED) == (
        "orbit web found no orbit serve running here; start one with orbit serve, or pass"
        " --connect or --remote."
    )


def test_no_serve_for_a_command_joining_only_here_advises_starting_one() -> None:
    assert word_no_serve("orbit batch", Targets.LOCAL_ONLY) == (
        "orbit batch found no orbit serve running here; start one with orbit serve."
    )


def seek_named(given: ClientFiles) -> Seeking:
    return Seeking(URL, None, given, messages.TOKEN_REFUSED)


SEEKING_LOCAL = Seeking(None, None, ClientFiles(), messages.TOKEN_REFUSED)


def test_a_named_target_is_found_without_asking_the_local_serve(
    monkeypatch: pytest.MonkeyPatch, config_dir: Path, tmp_path: Path
) -> None:
    def find_accepting(*args: object) -> FoundControlPlane:
        raise AssertionError("found the local serve")

    monkeypatch.setattr("orbit.cli.finding._find_accepting_control_plane", find_accepting)
    given = ClientFiles(token_file=tmp_path / "token")
    ctx = typer.Context(TyperCommand("test"))

    assert find_control_plane(ctx, None, config_dir, seek_named(given)) == FoundControlPlane(
        URL, given
    )


def test_a_named_target_beside_the_state_dir_exits_2_saying_so(
    monkeypatch: pytest.MonkeyPatch,
    config_dir: Path,
    state: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def is_option_given(ctx: typer.Context, name: str) -> bool:
        return name == "state"

    monkeypatch.setattr("orbit.cli.finding.is_option_given", is_option_given)
    ctx = typer.Context(TyperCommand("test"))

    with pytest.raises(typer.Exit) as exited:
        find_control_plane(ctx, state, config_dir, seek_named(ClientFiles()))
    assert exited.value.exit_code == 2
    assert "can't go with --connect" in capsys.readouterr().err


def test_without_a_named_target_the_local_serve_is_found(
    running: None, config_dir: Path, state: Path
) -> None:
    ctx = typer.Context(TyperCommand("test"))

    found = find_control_plane(ctx, state, config_dir, SEEKING_LOCAL)

    assert found is not None and found.url == URL


def test_without_a_named_target_or_a_running_serve_none_is_found(
    config_dir: Path, state: Path
) -> None:
    ctx = typer.Context(TyperCommand("test"))

    assert find_control_plane(ctx, state, config_dir, SEEKING_LOCAL) is None
