import os
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.core import TyperCommand

from orbit.agent.external.run_file import RunFile
from orbit.cli.finding import FoundControlPlane
from orbit.cli.joined import Asking, ask_joined, follow_joined, join_found
from orbit.cli.joining import ClientFiles, Joining
from orbit.headless.exchange import Connection
from orbit.headless.exchange_progress import Failed
from orbit.protocol import Link
from tests.overview_fakes import FakeConnection
from tests.server_fakes import URL

NO_SERVE = "Start orbit serve."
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

    monkeypatch.setattr("orbit.cli.finding.accepts", accepts)
    monkeypatch.setattr("orbit.cli.joined.joined_client", joined_client)
    RunFile(state).write(URL, os.getpid(), None)
    return fake


@pytest.fixture
def asking(state: Path) -> Asking:
    return Asking(typer.Context(TyperCommand("test")), state, None, NO_SERVE, CLIENT)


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
    assert capsys.readouterr().err.strip() == NO_SERVE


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
        typer.Context(TyperCommand("test")),
        FoundControlPlane(URL, ClientFiles(token, ca)),
        config_dir,
    )

    assert client is fake
    [(url, joining)] = joined
    assert (url, joining.token_file, joining.ca, joining.opening) == (URL, token, ca, None)
