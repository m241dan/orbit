"""``orbit web``: the web app served, its WebSockets relayed to the control plane it joins."""

import asyncio
import os
import socket
import ssl
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from typer.testing import CliRunner
from websockets.asyncio.client import connect
from websockets.sync.server import ServerConnection, serve
from websockets.typing import Origin

from orbit.agent.domain.server import LocalTls
from orbit.agent.external.run_file import RunFile
from orbit.cli import app
from orbit.cli.web import BUILT_ASSETS, NO_SERVE
from orbit.client import HandshakeRefused, TokenRejected, messages
from orbit.execution.cancelling import stop
from orbit.web import relay
from orbit.web.relay import UpstreamOpener, WebConfig
from tests.server_fakes import URL
from tests.tls_certs import make_ca, make_client

runner = CliRunner()


@dataclass
class Relay:
    """The relay ``orbit web`` started: the config it served, the upstream each opener was
    built for, and the URL it says it serves on."""

    served: str = "http://127.0.0.1:8433/"
    configs: list[WebConfig] = field(default_factory=list)
    upstreams: list[tuple[str, Path | None, ssl.SSLContext | None]] = field(default_factory=list)

    def open_upstream_for(
        self, url: str, token_file: Path | None, ssl_context: ssl.SSLContext | None
    ) -> UpstreamOpener:
        self.upstreams.append((url, token_file, ssl_context))
        return relay.open_upstream_for(url, token_file, ssl_context)

    async def serve_web(
        self, config: WebConfig, open_upstream: UpstreamOpener, ready: Callable[[str], None]
    ) -> None:
        self.configs.append(config)
        ready(self.served)


@pytest.fixture
def recording(monkeypatch: pytest.MonkeyPatch) -> Relay:
    fake = Relay()
    monkeypatch.setattr("orbit.cli.web.serve_web", fake.serve_web)
    monkeypatch.setattr("orbit.cli.web.open_upstream_for", fake.open_upstream_for)
    return fake


@pytest.fixture
def assets(tmp_path: Path) -> Path:
    """A directory holding a built web app."""
    path = tmp_path / "built"
    path.mkdir()
    (path / "index.html").write_text("<!doctype html><title>orbit</title>")
    return path


def web(assets: Path, *args: str) -> list[str]:
    """The arguments of ``orbit web`` serving ``assets`` with ``args``."""
    return ["web", "--assets", str(assets), *args]


@pytest.mark.usefixtures("token_file")
def test_web_relays_to_the_control_plane_connect_names_saying_where_it_serves(
    recording: Relay, assets: Path, token_file: Path
) -> None:
    result = runner.invoke(app, web(assets, "--connect", URL))
    assert result.exit_code == 0, result.output
    assert result.stdout == f"orbit web serving http://127.0.0.1:8433/ for {URL}\n"
    (config,) = recording.configs
    assert (config.host, config.port, config.assets, config.url) == ("127.0.0.1", 8433, assets, URL)
    assert config.allowed_hosts == frozenset()
    assert recording.upstreams == [(URL, token_file, None)]


@pytest.mark.usefixtures("token_file")
def test_allow_host_given_twice_allows_both_names(recording: Relay, assets: Path) -> None:
    args = web(assets, "--connect", URL, "--allow-host", "a", "--allow-host", "b")
    assert runner.invoke(app, args).exit_code == 0
    assert recording.configs[0].allowed_hosts == {"a", "b"}


@pytest.mark.usefixtures("token_file")
def test_listen_takes_an_ipv6_address_in_brackets(recording: Relay, assets: Path) -> None:
    result = runner.invoke(app, web(assets, "--connect", URL, "--listen", "[::1]:8433"))
    assert result.exit_code == 0, result.output
    assert (recording.configs[0].host, recording.configs[0].port) == ("::1", 8433)


@pytest.mark.usefixtures("token_file")
@pytest.mark.parametrize("listen", ["127.0.0.1", "127.0.0.1:port", "127.0.0.1:65536", ":8433"])
def test_a_malformed_listen_exits_naming_the_flag(
    recording: Relay, assets: Path, listen: str
) -> None:
    result = runner.invoke(app, web(assets, "--connect", URL, "--listen", listen))
    assert result.exit_code == 2
    assert f"--listen takes HOST:PORT, such as 127.0.0.1:8433, not {listen}." in result.stderr
    assert recording.configs == []


@pytest.mark.usefixtures("token_file")
def test_assets_without_an_index_exit_saying_how_to_build_them(
    recording: Relay, tmp_path: Path
) -> None:
    result = runner.invoke(app, web(tmp_path, "--connect", URL))
    assert result.exit_code == 2
    assert result.stderr == (
        f"The web app isn't built in {tmp_path}: run npm --prefix web ci and npm --prefix web"
        " run build, or pass --assets.\n"
    )
    assert recording.configs == []


@pytest.mark.usefixtures("token_file")
def test_the_assets_default_to_those_built_into_the_package(
    monkeypatch: pytest.MonkeyPatch, recording: Relay, tmp_path: Path
) -> None:
    monkeypatch.setattr("orbit.cli.web.BUILT_ASSETS", tmp_path)
    result = runner.invoke(app, ["web", "--connect", URL])
    assert result.exit_code == 2
    assert f"The web app isn't built in {tmp_path}:" in result.stderr


def test_the_built_assets_sit_beside_the_web_package() -> None:
    assert Path(relay.__file__).parent / "assets" == BUILT_ASSETS


@pytest.mark.usefixtures("token_file")
def test_connect_with_remote_exits_as_chat_does(recording: Relay, assets: Path) -> None:
    result = runner.invoke(app, web(assets, "--connect", "wss://h:1/", "--remote", "x"))
    assert result.exit_code == 2
    assert "--remote names the control plane to connect to, so it can't go with --connect." in (
        result.stderr
    )
    assert recording.configs == []


@pytest.mark.usefixtures("token_file")
def test_a_url_other_than_ws_or_wss_exits(recording: Relay, assets: Path) -> None:
    result = runner.invoke(app, web(assets, "--connect", "http://x"))
    assert result.exit_code == 2
    assert "--connect takes a wss:// or ws:// URL, not http://x." in result.stderr


def test_a_client_certificate_cant_go_with_a_token_file(recording: Relay, assets: Path) -> None:
    args = web(assets, "--connect", URL, "--cert", "c", "--key", "k", "--token-file", "t")
    result = runner.invoke(app, args)
    assert result.exit_code == 2
    assert "can't go with --token-file" in result.stderr
    assert recording.configs == []


@pytest.mark.usefixtures("token_file")
def test_state_dir_with_connect_exits(recording: Relay, assets: Path) -> None:
    result = runner.invoke(app, web(assets, "--connect", URL, "--state-dir", "d"))
    assert result.exit_code == 2
    assert "--state-dir says where a control plane run here keeps its state" in result.stderr


@pytest.mark.usefixtures("token_file")
def test_plaintext_beyond_loopback_exits(recording: Relay, assets: Path) -> None:
    url = "ws://example.com:7433/"
    result = runner.invoke(app, web(assets, "--connect", url))
    assert result.exit_code == 2
    assert messages.PLAINTEXT_NOT_LOOPBACK.format(url=url, host="example.com") in result.stderr
    assert recording.configs == []


def test_an_unreadable_token_file_exits_naming_it(
    recording: Relay, assets: Path, tmp_path: Path
) -> None:
    missing = tmp_path / "missing"
    result = runner.invoke(app, web(assets, "--connect", URL, "--token-file", str(missing)))
    assert result.exit_code == 2
    assert f"The token file can't be read. {missing}: " in result.stderr
    assert recording.configs == []


@pytest.mark.usefixtures("token_file")
def test_a_wss_url_is_verified_by_the_ca_given(
    recording: Relay, assets: Path, tmp_path: Path
) -> None:
    missing = tmp_path / "missing.pem"
    result = runner.invoke(app, web(assets, "--connect", "wss://h:1/", "--ca", str(missing)))
    assert result.exit_code == 2
    assert f"The CA file can't be read. {missing}: " in result.stderr


def test_a_client_certificate_is_shown_rather_than_the_token(
    recording: Relay, assets: Path, tmp_path: Path
) -> None:
    ca = make_ca(tmp_path)
    client = make_client(ca, tmp_path)
    url = "wss://orbit.example.lan:7433/"
    flags = ["--ca", str(ca.path), "--cert", str(client.cert), "--key", str(client.key)]
    result = runner.invoke(app, web(assets, "--connect", url, *flags))
    assert result.exit_code == 0, result.output
    ((upstream_url, token_file, context),) = recording.upstreams
    assert (upstream_url, token_file) == (url, None)
    assert context is not None and context.check_hostname


@dataclass
class Plane:
    """What the control plane found here says of the token: takes it if ``answer``, can't be
    reached if false, turns it away if ``None``, or refuses the handshake with ``refusal``."""

    answer: bool | None = True
    refusal: str | None = None

    async def accepts(
        self, url: str, token: str | None, ssl_context: ssl.SSLContext | None = None
    ) -> bool:
        if self.refusal is not None:
            raise HandshakeRefused(self.refusal)
        if self.answer is None:
            raise TokenRejected()
        return self.answer


@pytest.fixture
def plane(monkeypatch: pytest.MonkeyPatch, state: Path) -> Plane:
    """A control plane running on the state directory, as its run file says."""
    fake = Plane()
    monkeypatch.setattr("orbit.cli.joining.accepts", fake.accepts)
    RunFile(state).write(URL, os.getpid(), None)
    return fake


@pytest.mark.usefixtures("plane")
def test_web_relays_to_the_orbit_serve_running_here_with_its_files(
    recording: Relay, assets: Path, token_file: Path
) -> None:
    result = runner.invoke(app, web(assets))
    assert result.exit_code == 0, result.output
    assert recording.configs[0].url == URL
    assert recording.upstreams == [(URL, token_file, None)]


def test_web_with_no_orbit_serve_running_exits(recording: Relay, assets: Path) -> None:
    result = runner.invoke(app, web(assets))
    assert result.exit_code == 2
    assert result.stderr == f"{NO_SERVE}\n"
    assert recording.configs == []


def test_client_files_with_nothing_to_join_exit_as_no_orbit_serve(
    recording: Relay, assets: Path, tmp_path: Path
) -> None:
    result = runner.invoke(app, web(assets, "--token-file", str(tmp_path / "t")))
    assert result.exit_code == 2
    assert result.stderr == f"{NO_SERVE}\n"


@pytest.mark.usefixtures("token_file")
def test_a_refused_token_stops_web_naming_the_token_file(
    recording: Relay, assets: Path, plane: Plane, token_file: Path
) -> None:
    plane.answer = None
    result = runner.invoke(app, web(assets))
    assert result.exit_code == 2
    assert messages.LOCAL_TOKEN_REFUSED_JOIN_ONLY.format(path=token_file) in result.stderr
    assert "--local" not in result.stderr


@pytest.mark.usefixtures("token_file")
def test_a_refused_handshake_stops_web_saying_why(
    recording: Relay, assets: Path, plane: Plane
) -> None:
    plane.refusal = "The server wants a client certificate."
    result = runner.invoke(app, web(assets))
    assert result.exit_code == 2
    assert result.stderr == "The server wants a client certificate.\n"


@pytest.mark.usefixtures("plane")
def test_an_unreadable_token_stops_web_looking_here(recording: Relay, assets: Path) -> None:
    result = runner.invoke(app, web(assets))
    assert result.exit_code == 2
    assert "The token file can't be read." in result.stderr


def test_a_mutual_tls_serve_with_no_local_client_certificate_stops_web_naming_the_keys(
    recording: Relay, assets: Path, plane: Plane, state: Path, config_dir: Path
) -> None:
    tls_url = "wss://127.0.0.1:4567/"
    local = LocalTls(mutual=True, ca=str(state / "ca.pem"), hostname="localhost")
    RunFile(state).write(tls_url, os.getpid(), local)
    result = runner.invoke(app, web(assets))
    assert result.exit_code == 2
    path = config_dir / "config.toml"
    assert messages.LOCAL_CLIENT_CERT_MISSING.format(url=tls_url, path=path) in result.stderr
    assert recording.configs == []


@pytest.mark.usefixtures("token_file")
def test_ctrl_c_stops_web_with_status_0(monkeypatch: pytest.MonkeyPatch, assets: Path) -> None:
    async def interrupted(*args: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("orbit.cli.web.serve_web", interrupted)
    result = runner.invoke(app, web(assets, "--connect", URL))
    assert result.exit_code == 0, result.output


@pytest.mark.usefixtures("token_file")
def test_a_port_already_taken_exits_saying_it_cant_listen(assets: Path) -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        listen = f"127.0.0.1:{taken.getsockname()[1]}"
        result = runner.invoke(app, web(assets, "--connect", URL, "--listen", listen))
    assert result.exit_code == 2
    assert result.stderr.startswith(f"Can't listen on {listen}: ")


@pytest.fixture
def upstream() -> Iterator[str]:
    """The URL of a stand-in control plane echoing every frame, on a thread of its own."""

    def echo(connection: ServerConnection) -> None:
        for message in connection:
            connection.send(message)

    with serve(echo, "127.0.0.1", 0) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"ws://127.0.0.1:{server.socket.getsockname()[1]}/"
        finally:
            server.shutdown()
            thread.join(5)


def through_the_relay(echoed: list[str], talk: bool) -> object:
    """A ``serve_web`` that serves for real until ready, then, if ``talk``, sends a frame
    through the relay and notes in ``echoed`` what comes back, and stops."""

    async def serve_once(
        config: WebConfig, open_upstream: UpstreamOpener, ready: Callable[[str], None]
    ) -> None:
        urls: asyncio.Queue[str] = asyncio.Queue()

        def noted(served: str) -> None:
            ready(served)
            urls.put_nowait(served)

        task = asyncio.create_task(relay.serve_web(config, open_upstream, noted))
        try:
            served = await asyncio.wait_for(urls.get(), 5)
            if talk:
                origin = Origin(served.removesuffix("/"))
                ws_url = served.replace("http://", "ws://") + "ws"
                async with connect(ws_url, origin=origin) as browser:
                    await browser.send("hello")
                    echoed.append(str(await asyncio.wait_for(browser.recv(), 5)))
        finally:
            await stop(task)

    return serve_once


@pytest.mark.usefixtures("token_file")
def test_web_serves_for_real_relaying_frames_to_the_control_plane(
    monkeypatch: pytest.MonkeyPatch, assets: Path, upstream: str
) -> None:
    echoed: list[str] = []
    monkeypatch.setattr("orbit.cli.web.serve_web", through_the_relay(echoed, talk=True))
    result = runner.invoke(app, web(assets, "--connect", upstream, "--listen", "127.0.0.1:0"))
    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("orbit web serving http://127.0.0.1:")
    assert result.stdout.endswith(f"/ for {upstream}\n")
    assert echoed == ["hello"]


@pytest.mark.usefixtures("token_file")
def test_listen_on_every_address_binds_a_port_the_system_chooses(
    monkeypatch: pytest.MonkeyPatch, assets: Path
) -> None:
    monkeypatch.setattr("orbit.cli.web.serve_web", through_the_relay([], talk=False))
    result = runner.invoke(app, web(assets, "--connect", URL, "--listen", "0.0.0.0:0"))
    assert result.exit_code == 0, result.output
    served = result.stdout.split()[3]
    assert served.startswith("http://0.0.0.0:") and not served.endswith(":0/")


def test_an_unknown_remote_exits_listing_those_configured(
    recording: Relay, assets: Path, config_dir: Path
) -> None:
    config_dir.mkdir(exist_ok=True)
    path = config_dir / "config.toml"
    path.write_text(f'[remotes.work]\nurl = "{URL}"\n\n[remotes.home]\nurl = "{URL}"\n')
    result = runner.invoke(app, web(assets, "--remote", "nope"))
    assert result.exit_code == 2
    assert f"No remote named nope in {path}; the remotes configured are home, work." in (
        result.stderr
    )
    assert recording.configs == []


def test_an_unknown_remote_without_any_configured_says_so(
    recording: Relay, assets: Path, config_dir: Path
) -> None:
    result = runner.invoke(app, web(assets, "--remote", "nope"))
    assert result.exit_code == 2
    assert (
        f"No remote named nope: none are configured in {config_dir / 'config.toml'}; add a"
        " [remotes.nope] table" in result.stderr
    )


@pytest.mark.usefixtures("plane")
def test_a_client_certificate_given_is_shown_to_the_orbit_serve_running_here(
    recording: Relay, assets: Path, tmp_path: Path
) -> None:
    client = make_client(make_ca(tmp_path), tmp_path)
    result = runner.invoke(app, web(assets, "--cert", str(client.cert), "--key", str(client.key)))
    assert result.exit_code == 0, result.output
    ((upstream_url, token_file, _),) = recording.upstreams
    assert (upstream_url, token_file) == (URL, None)
