"""``orbit egress``: its options checked, and where it relays said."""

import socket
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orbit.agent.domain.egress import Upstream
from orbit.cli import app

runner = CliRunner()


Served = tuple[int, Upstream, int | None, Path]
"""What ``orbit egress`` served: its relay's port, its upstream, its proxy's port, if any, and
its allow file."""


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> list[Served]:
    """What ``orbit egress`` served, without serving it."""
    return serve_recorded(monkeypatch)


def serve_recorded(monkeypatch: pytest.MonkeyPatch) -> list[Served]:
    """What ``orbit egress`` serves, recorded once it's run, without serving it."""
    seen: list[Served] = []

    async def serve_gateway(
        relay: socket.socket, upstream: Upstream, proxy: socket.socket | None, allow_file: Path
    ) -> None:
        proxy_port = None if proxy is None else proxy.getsockname()[1]
        seen.append((relay.getsockname()[1], upstream, proxy_port, allow_file))
        relay.close()
        if proxy is not None:
            proxy.close()

    monkeypatch.setattr("orbit.cli.egress.serve_gateway", serve_gateway)
    return seen


def test_it_relays_from_the_listen_address_to_the_upstream(
    served: list[Served],
) -> None:
    result = runner.invoke(
        app, ["egress", "--listen", "127.0.0.1:0", "--upstream", "http://orbit:18779/mcp"]
    )

    assert result.exit_code == 0, result.output
    assert "orbit egress relaying 127.0.0.1:0 to http://orbit:18779/mcp" in result.output
    [(port, upstream, _, _)] = served
    assert port > 0
    assert upstream == Upstream("orbit", 18779, "/mcp")


def test_a_listen_address_without_a_port_is_refused(served: list[Served]) -> None:
    result = runner.invoke(
        app, ["egress", "--listen", "0.0.0.0", "--upstream", "http://orbit:1/mcp"]
    )

    assert result.exit_code == 2
    assert "--listen takes HOST:PORT, such as 0.0.0.0:8080, not 0.0.0.0." in result.output
    assert served == []


def test_an_upstream_that_isnt_plain_http_is_refused(served: list[Served]) -> None:
    result = runner.invoke(
        app, ["egress", "--listen", "127.0.0.1:0", "--upstream", "https://orbit:1/mcp"]
    )

    assert result.exit_code == 2
    assert "--upstream takes an http:// URL with a port and a path" in result.output
    assert served == []


def test_an_address_that_cant_be_listened_on_is_said(served: list[Served]) -> None:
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


UPSTREAM = "http://orbit:18779/mcp"


def test_with_a_proxy_address_it_also_proxies_as_its_allow_file_allows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen = serve_recorded(monkeypatch)
    allow_file = tmp_path / "allow.json"
    arguments = ["--proxy-listen", "127.0.0.1:0", "--allow-file", str(allow_file)]

    result = runner.invoke(
        app, ["egress", "--listen", "127.0.0.1:0", "--upstream", UPSTREAM, *arguments]
    )

    assert result.exit_code == 0, result.output
    assert f"orbit egress proxying on 127.0.0.1:0 as {allow_file} allows" in result.output
    [(_, _, proxy_port, allowed_by)] = seen
    assert proxy_port is not None and proxy_port > 0
    assert allowed_by == allow_file


def test_without_a_proxy_address_it_only_relays(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = serve_recorded(monkeypatch)

    result = runner.invoke(app, ["egress", "--listen", "127.0.0.1:0", "--upstream", UPSTREAM])

    assert result.exit_code == 0, result.output
    [(_, _, proxy_port, allow_file)] = seen
    assert (proxy_port, allow_file) == (None, Path("/tmp/orbit-gateway-allow.json"))


def test_a_proxy_address_without_a_port_is_refused(served: list[Served]) -> None:
    result = runner.invoke(
        app,
        ["egress", "--listen", "127.0.0.1:0", "--upstream", UPSTREAM, "--proxy-listen", "x"],
    )

    assert result.exit_code == 2
    assert "--proxy-listen takes HOST:PORT, such as 0.0.0.0:3128, not x." in result.output
    assert served == []


def test_a_proxy_address_that_cant_be_listened_on_is_said(
    served: list[Served],
) -> None:
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    try:
        proxy = f"127.0.0.1:{taken.getsockname()[1]}"
        result = runner.invoke(
            app,
            ["egress", "--listen", "127.0.0.1:0", "--upstream", UPSTREAM, "--proxy-listen", proxy],
        )
    finally:
        taken.close()

    assert result.exit_code == 2
    assert f"Can't listen on {proxy}: " in result.output
    assert served == []
