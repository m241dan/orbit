"""``orbit egress``: its options checked, and where it relays said."""

import socket

import pytest
from typer.testing import CliRunner

from orbit.agent.domain.egress import Upstream
from orbit.cli import app

runner = CliRunner()


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, Upstream]]:
    """The listening ports and upstreams ``orbit egress`` served, without serving them."""
    seen: list[tuple[int, Upstream]] = []

    async def serve_egress(sock: socket.socket, upstream: Upstream) -> None:
        seen.append((sock.getsockname()[1], upstream))
        sock.close()

    monkeypatch.setattr("orbit.cli.egress.serve_egress", serve_egress)
    return seen


def test_it_relays_from_the_listen_address_to_the_upstream(
    served: list[tuple[int, Upstream]],
) -> None:
    result = runner.invoke(
        app, ["egress", "--listen", "127.0.0.1:0", "--upstream", "http://orbit:18779/mcp"]
    )

    assert result.exit_code == 0, result.output
    assert "orbit egress relaying 127.0.0.1:0 to http://orbit:18779/mcp" in result.output
    [(port, upstream)] = served
    assert port > 0
    assert upstream == Upstream("orbit", 18779, "/mcp")


def test_a_listen_address_without_a_port_is_refused(served: list[tuple[int, Upstream]]) -> None:
    result = runner.invoke(
        app, ["egress", "--listen", "0.0.0.0", "--upstream", "http://orbit:1/mcp"]
    )

    assert result.exit_code == 2
    assert "--listen takes HOST:PORT, such as 0.0.0.0:8080, not 0.0.0.0." in result.output
    assert served == []


def test_an_upstream_that_isnt_plain_http_is_refused(served: list[tuple[int, Upstream]]) -> None:
    result = runner.invoke(
        app, ["egress", "--listen", "127.0.0.1:0", "--upstream", "https://orbit:1/mcp"]
    )

    assert result.exit_code == 2
    assert "--upstream takes an http:// URL with a port and a path" in result.output
    assert served == []


def test_an_address_that_cant_be_listened_on_is_said(served: list[tuple[int, Upstream]]) -> None:
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    try:
        listen = f"127.0.0.1:{taken.getsockname()[1]}"
        result = runner.invoke(
            app, ["egress", "--listen", listen, "--upstream", "http://orbit:1/mcp"]
        )
    finally:
        taken.close()

    assert result.exit_code == 2
    assert f"Can't listen on {listen}: " in result.output
    assert served == []
