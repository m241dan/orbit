"""The runner's gateway against a real test Podman: a Python image running the relay module
relays a stand-in MCP server's ``tools/list`` to a run on a run network that reaches nothing
else. It runs only when asked for, as ``tests/real_podman.py`` says."""

import asyncio
import random
import shutil
import subprocess
import uuid
from collections.abc import AsyncIterator, Sequence
from ipaddress import IPv4Network
from pathlib import Path

import pytest

import orbit.agent.domain.egress
import orbit.agent.external.egress_proxy
import orbit.execution
from orbit.agent.domain.containers import BuildSpec, ContainerSpec, RunNetwork
from orbit.agent.domain.runner_networks import (
    GatewaySettings,
    GatewayTarget,
    name_egress_network,
    name_run_network,
)
from orbit.agent.external.podman_runner import OutputStream, PodmanRunner
from tests.real_podman import TEST_LABEL, PodmanRun, build_env, needs_podman, remove_images

pytestmark = [pytest.mark.podman, needs_podman]

PYTHON = "docker.io/library/python:3.14-slim"
"""The image the gateway, the stand-in server and the run start from."""

LIBRARIES = (
    "starlette",
    "httpx",
    "httpcore",
    "h11",
    "anyio",
    "idna",
    "certifi",
    "uvicorn",
    "click",
    "typing_extensions",
)
"""The packages the relay imports, copied from this environment, which runs the same Python."""

TOKEN = "Bearer made-up"

STAND_IN_PORT = 9000

WAIT = 60
"""Seconds a command in the run has, at most, to finish."""

# The ``orbit`` the gateway runs: ``orbit egress --listen HOST:PORT --upstream URL``, served by
# the relay module alone.
SHIM = """\
#!/usr/local/bin/python
import asyncio, sys
from orbit.agent.domain.egress import parse_listen, parse_upstream
from orbit.agent.external.egress_proxy import open_listener, serve_egress
_, _, _, listen, _, upstream = sys.argv
asyncio.run(serve_egress(open_listener(parse_listen(listen)), parse_upstream(upstream)))
"""

CONTAINERFILE = f"""\
FROM {PYTHON}
COPY site /opt/egress
COPY orbit /usr/local/bin/orbit
ENV PYTHONPATH=/opt/egress
"""

# A stand-in for orbit serve's MCP host: answers a ``tools/list`` POSTed to /mcp naming
# ``Host: 127.0.0.1:<port>`` and carrying the token, as Orbit's host check and token would.
STAND_IN = f"""\
import http.server, json
class Answer(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        allowed = self.headers["Host"] == "127.0.0.1:{STAND_IN_PORT}" and self.path == "/mcp"
        status = 200 if allowed and self.headers["Authorization"] == "{TOKEN}" else 421
        tools = [{{"name": "echo", "inputSchema": {{"type": "object"}}}}]
        answer = json.dumps({{"jsonrpc": "2.0", "id": body["id"], "result": {{"tools": tools}}}})
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(answer.encode())
http.server.ThreadingHTTPServer(("0.0.0.0", {STAND_IN_PORT}), Answer).serve_forever()
"""

# What the run does: lists the tools through the gateway, retrying while it starts, then tries
# an outside address, which it must not reach.
CLIENT = f"""\
import json, socket, sys, time, urllib.request
request = json.dumps({{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}}).encode()
for _ in range(60):
    try:
        asked = urllib.request.Request(
            sys.argv[1], request, {{"Authorization": "{TOKEN}", "Content-Type": "application/json"}}
        )
        print(urllib.request.urlopen(asked, timeout=10).read().decode())
        break
    except OSError:
        time.sleep(0.5)
try:
    socket.create_connection(("1.1.1.1", 80), timeout=5).close()
    print("outside: reached")
except OSError:
    print("outside: unreachable")
"""


def write_context(context: Path) -> None:
    """Lay out the gateway image's build context in ``context``: the relay's libraries, the
    relay's modules in an ``orbit`` package of their own, and the shim."""
    site = context / "site"
    for library in LIBRARIES:
        found = __import__(library).__file__
        assert found is not None
        if Path(found).name == "__init__.py":
            shutil.copytree(Path(found).parent, site / library)
        else:
            shutil.copy(found, site)
    for package in ("orbit", "orbit/agent", "orbit/agent/domain", "orbit/agent/external"):
        (site / package).mkdir(parents=True, exist_ok=True)
        (site / package / "__init__.py").write_text("")
    shutil.copy(orbit.agent.domain.egress.__file__, site / "orbit/agent/domain/egress.py")
    shutil.copy(
        orbit.agent.external.egress_proxy.__file__, site / "orbit/agent/external/egress_proxy.py"
    )
    shutil.copytree(Path(orbit.execution.__file__).parent, site / "orbit/execution")
    (context / "orbit").write_text(SHIM)
    (context / "orbit").chmod(0o755)
    (context / "Containerfile").write_text(CONTAINERFILE)


async def discard_output(stream: OutputStream, chunk: bytes) -> None:
    """Drop a chunk of a build's output."""


def podman(run: PodmanRun, *arguments: str) -> None:
    """Run the test Podman with ``arguments``, ignoring how it ends, as for cleaning up."""
    subprocess.run(
        [*run.podman, *arguments], env=build_env(run.home), capture_output=True, timeout=120
    )


@pytest.fixture
async def gateway_runner(
    test_podman: PodmanRun, scratch_dir: Path
) -> AsyncIterator[tuple[PodmanRunner, str]]:
    """A runner of its own with a gateway image built for it, a pool of its own, and its id;
    its containers, networks and image are removed when the test ends."""
    context = scratch_dir / "gateway"
    write_context(context)
    runner_id = f"test-{uuid.uuid4().hex[:12]}"
    builder = PodmanRunner(test_podman.podman, runner_id, [str(scratch_dir)])
    labels = {TEST_LABEL: test_podman.run_id}
    image = await builder.build(
        BuildSpec(str(context), "Containerfile", None, labels), discard_output
    )
    pool = IPv4Network(f"10.{random.randrange(214, 250)}.0.0/16")
    runner = PodmanRunner(test_podman.podman, runner_id, [], 0, GatewaySettings(image, pool))
    try:
        yield runner, runner_id
    finally:
        await runner.remove_leftovers()
        remove_images(test_podman, [image])


async def run_client(runner: PodmanRunner, container_id: str, url: str) -> str:
    """What the run's client prints asking ``url`` for the tools."""
    async with runner.exec(container_id, ["python", "-c", CLIENT, url], "/", {}) as process:
        output, _ = await asyncio.wait_for(process.communicate(b""), WAIT)
    return output.decode()


def start_stand_in(run: PodmanRun, name: str, network: str) -> None:
    """Start the stand-in MCP server as ``name`` on ``network``."""
    subprocess.run(
        [
            *run.podman,
            "run",
            "--detach",
            "--name",
            name,
            "--label",
            f"{TEST_LABEL}={run.run_id}",
            "--network",
            network,
            PYTHON,
            "python",
            "-c",
            STAND_IN,
        ],
        env=build_env(run.home),
        capture_output=True,
        check=True,
        timeout=120,
    )


async def test_a_run_on_its_run_network_lists_the_tools_through_the_gateway_alone(
    gateway_runner: tuple[PodmanRunner, str], test_podman: PodmanRun
) -> None:
    runner, runner_id = gateway_runner
    workspace_id = uuid.uuid4().hex
    stand_in = f"stand-in-{runner_id}"
    networks: Sequence[str] = (
        name_run_network(runner_id, workspace_id),
        name_egress_network(runner_id),
    )
    try:
        url = await runner.ensure_gateway(GatewayTarget(stand_in, STAND_IN_PORT, workspace_id))
        start_stand_in(test_podman, stand_in, name_egress_network(runner_id))
        spec = ContainerSpec(
            PYTHON,
            "root",
            (),
            {},
            RunNetwork(workspace_id),
            None,
            None,
            {TEST_LABEL: test_podman.run_id},
        )
        container_id = await runner.start(spec)
        printed = await run_client(runner, container_id, url)
    finally:
        podman(test_podman, "rm", "--force", stand_in)
        await runner.remove_leftovers()
        for network in networks:
            podman(test_podman, "network", "rm", "--force", network)

    assert url == f"http://orbit-gateway-{runner_id}:8080/mcp"
    assert '"name": "echo"' in printed
    assert "outside: unreachable" in printed
