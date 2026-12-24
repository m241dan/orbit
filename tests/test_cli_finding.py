from pathlib import Path

import pytest
import typer
from typer.core import TyperCommand

from orbit.cli.finding import FoundControlPlane, Seeking, Targets, find_control_plane, word_no_serve
from orbit.cli.joining import ClientFiles
from orbit.client import messages
from tests.server_fakes import URL


def test_no_serve_for_a_command_joining_only_here_advises_starting_one() -> None:
    assert word_no_serve("orbit batch", Targets.LOCAL_ONLY) == (
        "orbit batch found no orbit serve running here; start one with orbit serve."
    )


def test_a_named_target_is_found_without_asking_the_local_serve(
    monkeypatch: pytest.MonkeyPatch, config_dir: Path, tmp_path: Path
) -> None:
    def find_accepting(*args: object) -> FoundControlPlane:
        raise AssertionError("found the local serve")

    monkeypatch.setattr("orbit.cli.finding.find_accepting_control_plane", find_accepting)
    given = ClientFiles(token_file=tmp_path / "token")
    ctx = typer.Context(TyperCommand("test"))

    assert find_control_plane(
        ctx, None, config_dir, Seeking(URL, None, given, messages.TOKEN_REFUSED)
    ) == FoundControlPlane(URL, given)
