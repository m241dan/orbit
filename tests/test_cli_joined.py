import os
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.core import TyperCommand

from orbit.agent.external.run_file import RunFile
from orbit.cli.joined import (
    Asking,
    Seeking,
    ask_joined,
    find_named_or_local,
    follow_joined,
    join_found,
)
from orbit.cli.joining import ClientFiles, Discovered, Joining
from orbit.client import messages
from orbit.headless.exchange import Connection
from orbit.headless.exchange_progress import Failed
from orbit.protocol import Link
from tests.overview_fakes import FakeConnection
from tests.server_fakes import URL

NEEDS_SERVE = "Start orbit serve."
CLIENT = "orbit-test 1.0"
DETACHED = "Detached."


class Broke(Exception):
    pass


@pytest.fixture
def connection(monkeypatch: pytest.MonkeyPatch, state: Path, token_file: Path) -> FakeConnection:
    fake = FakeConnection()

    async def accepts(*args: object) -> bool:
        return True

    def joined_client(url: str, joining: Any) -> FakeConnection:
        return fake

    monkeypatch.setattr("orbit.cli.joining.accepts", accepts)
    monkeypatch.setattr("orbit.cli.joined.joined_client", joined_client)
    RunFile(state).write(URL, os.getpid(), None)
    return fake


@pytest.fixture
def asking(state: Path) -> Asking:
    return Asking(typer.Context(TyperCommand("test")), state, None, NEEDS_SERVE, CLIENT)


type Asked = tuple[object, object, str]


async def answer(connection: Connection, link: Link, client: str) -> Asked | Failed:
    return connection, link, client


async def refuse(connection: Connection, link: Link, client: str) -> Asked | Failed:
    return Failed("Refused.")


async def interrupt(connection: Connection, link: Link, client: str) -> Asked | Failed:
    raise KeyboardInterrupt


async def break_down(connection: Connection, link: Link, client: str) -> Asked | Failed:
    raise Broke


def test_asking_gives_the_job_the_client_as_connection_and_link_and_closes_the_client(
    connection: FakeConnection, asking: Asking
) -> None:
    assert ask_joined(asking, answer) == (connection, connection, CLIENT)
    assert connection.closed


def test_asking_failed_exits_1_saying_why_and_closes_the_client(
    connection: FakeConnection, asking: Asking, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(typer.Exit) as exited:
        ask_joined(asking, refuse)
    assert exited.value.exit_code == 1
    assert capsys.readouterr().err.strip() == "Refused."
    assert connection.closed


def test_asking_a_job_that_raises_closes_the_client(
    connection: FakeConnection, asking: Asking
) -> None:
    with pytest.raises(Broke):
        ask_joined(asking, break_down)
    assert connection.closed


def test_asking_without_a_running_orbit_serve_exits_1_saying_so(
    asking: Asking, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(typer.Exit) as exited:
        ask_joined(asking, answer)
    assert exited.value.exit_code == 1
    assert capsys.readouterr().err.strip() == NEEDS_SERVE


def test_following_gives_the_job_the_client_as_connection_and_link_and_closes_the_client(
    connection: FakeConnection, asking: Asking
) -> None:
    assert follow_joined(asking, DETACHED, answer) == (connection, connection, CLIENT)
    assert connection.closed


def test_following_failed_exits_1_saying_why_and_closes_the_client(
    connection: FakeConnection, asking: Asking, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(typer.Exit) as exited:
        follow_joined(asking, DETACHED, refuse)
    assert exited.value.exit_code == 1
    assert capsys.readouterr().err.strip() == "Refused."
    assert connection.closed


def test_following_a_job_that_raises_closes_the_client(
    connection: FakeConnection, asking: Asking
) -> None:
    with pytest.raises(Broke):
        follow_joined(asking, DETACHED, break_down)
    assert connection.closed


def test_following_interrupted_detaches_exiting_130_and_closes_the_client(
    connection: FakeConnection, asking: Asking, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(typer.Exit) as exited:
        follow_joined(asking, DETACHED, interrupt)
    assert exited.value.exit_code == 130
    assert capsys.readouterr().out.strip() == DETACHED
    assert connection.closed


def seek_named(given: ClientFiles) -> Seeking:
    return Seeking(URL, None, given, messages.TOKEN_REFUSED)


SEEKING_LOCAL = Seeking(None, None, ClientFiles(), messages.TOKEN_REFUSED)


def test_a_named_target_is_found_without_discovering_the_local_serve(
    monkeypatch: pytest.MonkeyPatch, config_dir: Path, tmp_path: Path
) -> None:
    def discover(*args: object) -> Discovered:
        raise AssertionError("discovered the local serve")

    monkeypatch.setattr("orbit.cli.joined.discover_control_plane", discover)
    given = ClientFiles(token_file=tmp_path / "token")
    ctx = typer.Context(TyperCommand("test"))

    assert find_named_or_local(ctx, None, config_dir, seek_named(given)) == Discovered(URL, given)


def test_a_named_target_beside_the_state_dir_exits_2_saying_so(
    monkeypatch: pytest.MonkeyPatch,
    config_dir: Path,
    state: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def is_option_given(ctx: typer.Context, name: str) -> bool:
        return name == "state"

    monkeypatch.setattr("orbit.cli.joining.is_option_given", is_option_given)
    ctx = typer.Context(TyperCommand("test"))

    with pytest.raises(typer.Exit) as exited:
        find_named_or_local(ctx, state, config_dir, seek_named(ClientFiles()))
    assert exited.value.exit_code == 2
    assert "can't go with --connect" in capsys.readouterr().err


def test_without_a_named_target_the_local_serve_is_found(
    connection: FakeConnection, config_dir: Path, state: Path
) -> None:
    ctx = typer.Context(TyperCommand("test"))

    found = find_named_or_local(ctx, state, config_dir, SEEKING_LOCAL)

    assert found is not None and found.url == URL


def test_without_a_named_target_or_a_running_serve_none_is_found(
    config_dir: Path, state: Path
) -> None:
    ctx = typer.Context(TyperCommand("test"))

    assert find_named_or_local(ctx, state, config_dir, SEEKING_LOCAL) is None


def test_joining_found_joins_its_url_showing_its_files(
    monkeypatch: pytest.MonkeyPatch, config_dir: Path, tmp_path: Path
) -> None:
    fake = FakeConnection()
    joined: list[tuple[str, Joining]] = []

    def joined_client(url: str, joining: Joining) -> FakeConnection:
        joined.append((url, joining))
        return fake

    monkeypatch.setattr("orbit.cli.joined.joined_client", joined_client)
    token = tmp_path / "token"
    ca = tmp_path / "ca.pem"

    client = join_found(
        typer.Context(TyperCommand("test")), Discovered(URL, ClientFiles(token, ca)), config_dir
    )

    assert client is fake
    [(url, joining)] = joined
    assert (url, joining.token_file, joining.ca, joining.opening) == (URL, token, ca, None)
