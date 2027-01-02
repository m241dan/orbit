import asyncio
import contextlib
import json
import random
import re
import subprocess
import uuid
from collections.abc import AsyncIterator, Sequence
from ipaddress import IPv4Network
from pathlib import Path

import pytest

from orbit.agent.application.ports import AgentLaunch, ContainerPlace, StartedContainer
from orbit.agent.application.tasks import make_id
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.containers import BuildSpec, ContainerSpec, RunNetwork
from orbit.agent.domain.kiro_forwarder import BUSYBOX, build_kiro_mcp_url
from orbit.agent.domain.runner_networks import (
    KIRO_MCP_PORT,
    GatewaySettings,
    GatewayTarget,
    name_egress_network,
    name_run_network,
)
from orbit.agent.domain.runner_rules import OwnedKind, build_remove_arguments
from orbit.agent.external.container_spawner import ContainerSpawner
from orbit.agent.external.kiro_forwarding import CONTAINED_FORWARDING, start_forwarder
from orbit.agent.external.podman_runner import PodmanRunner, RunnerSettings
from orbit.agent.external.runner_client import RunnerClient
from orbit.execution import ignore_awaited
from orbit.protocol import Settings
from tests.gateway_images import PYTHON, write_gateway_context
from tests.real_podman import (
    TEST_LABEL,
    PodmanRun,
    build_env,
    label_dockerfile,
    needs_podman,
    owning_images,
)
from tests.runner_sockets import served

pytestmark = [pytest.mark.podman, needs_podman]

READS = ["deploy/Containerfile"]

CONTAINERFILE = Path(__file__).parent.parent / "deploy" / "Containerfile"

KIRO_URL = build_kiro_mcp_url(KIRO_MCP_PORT)

TOKEN = "Bearer made-up"

STAND_IN_PORT = 9000

WAIT = 60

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


def podman(run: PodmanRun, *arguments: str) -> None:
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
    runner_id = f"test{uuid.uuid4().hex[:12]}"
    builder = PodmanRunner(test_podman.podman, runner_id, [str(scratch_dir)])
    labels = {TEST_LABEL: test_podman.run_id}
    with owning_images(test_podman) as owner:
        write_gateway_context(context, owner)
        image = await builder.build(
            BuildSpec(str(context), "Containerfile", None, labels), ignore_awaited
        )
        pool = IPv4Network(f"10.{random.randrange(214, 250)}.0.0/16")
        runner = PodmanRunner(
            test_podman.podman,
            runner_id,
            [],
            RunnerSettings(gateway=GatewaySettings(image, pool)),
        )
        try:
            yield runner, runner_id
        finally:
            await runner.remove_leftovers()


async def run_client(runner: PodmanRunner, container_id: str, url: str) -> str:
    async with runner.exec(container_id, ["python", "-c", CLIENT, url], "/", {}) as process:
        output, _ = await asyncio.wait_for(process.communicate(b""), WAIT)
    return output.decode()


def start_stand_in(run: PodmanRun, name: str, network: str, script: str = STAND_IN) -> None:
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
            script,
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
            {TEST_LABEL: test_podman.run_id},
        )
        container_id = (await runner.start(spec)).container_id
        printed = await run_client(runner, container_id, url)
    finally:
        podman(test_podman, *build_remove_arguments(OwnedKind.CONTAINER, (stand_in,)))
        await runner.remove_leftovers()
        for network in networks:
            podman(test_podman, "network", "rm", "--force", network)

    assert url == f"http://orbit-gateway-{runner_id}:8080/mcp"
    assert '"name": "echo"' in printed
    assert "outside: unreachable" in printed


HELD_SECONDS = 3

STREAMING_STAND_IN = f"""\
import http.server, time
class Answer(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        allowed = self.headers["Host"] == "127.0.0.1:{STAND_IN_PORT}" and self.path == "/mcp"
        self.send_response(200 if allowed and self.headers["Authorization"] == "{TOKEN}" else 421)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(b"data: first\\n\\n")
        self.wfile.flush()
        time.sleep({HELD_SECONDS})
        self.wfile.write(b"data: second\\n\\n")
http.server.ThreadingHTTPServer(("0.0.0.0", {STAND_IN_PORT}), Answer).serve_forever()
"""

STREAMING_CLIENT = f"""\
import json, sys, time, urllib.request
call = json.dumps({{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {{}}}}).encode()
asked = urllib.request.Request(
    sys.argv[1],
    call,
    {{
        "Authorization": "{TOKEN}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }},
)
def call():
    with urllib.request.urlopen(asked, timeout=30) as answer:
        first = answer.readline().decode()
        first_at = time.monotonic()
        rest = answer.read().decode()
    return {{"first": first, "rest": rest, "held": time.monotonic() - first_at}}
for _ in range(60):
    try:
        print(json.dumps(call()))
        break
    except OSError:
        time.sleep(0.5)
"""

KNOCK = """\
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=5).close()
    print("reached")
except OSError:
    print("refused")
"""

GONE = """\
import socket, sys, time
for _ in range(50):
    try:
        socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=5).close()
    except OSError:
        print("gone")
        break
    time.sleep(0.2)
else:
    print("still listening")
"""

BUSYBOX_COPY = re.compile(rf"^COPY --from=(?P<image>\S+) /bin/busybox {re.escape(BUSYBOX)}$", re.M)


def read_busybox_image() -> str:
    found = BUSYBOX_COPY.search(CONTAINERFILE.read_text())
    assert found is not None
    return found["image"]


async def run_python(runner: PodmanRunner, container_id: str, *arguments: str) -> str:
    """What the Python script ``arguments`` name printed in the container; raises
    ``AssertionError`` with what it said on stderr when it fails."""
    async with runner.exec(container_id, ["python", "-c", *arguments], "/", {}) as process:
        output, errors = await asyncio.wait_for(process.communicate(b""), WAIT)
    assert process.returncode == 0, errors.decode()
    return output.decode()


def launch_in(container_id: str, gateway_url: str) -> AgentLaunch:
    return AgentLaunch(
        Agent(id="agent-1", role="coder", task_id="1", token="made-up"),
        gateway_url,
        "Work.",
        Settings(),
        "/",
        "Instructions.",
        (),
        "w1",
        process_tag=make_id(),
        place=ContainerPlace(container_id, "/"),
    )


async def build_kiro_slice(builder: PodmanRunner, context: Path, labels: dict[str, str]) -> str:
    """A slice of the gateway's Python image with the tools image's busybox, as a Kiro turn's."""
    tools = await builder.build(
        BuildSpec(str(context), "Containerfile", None, labels), ignore_awaited
    )
    return await builder.add_slice(PYTHON, tools, labels, ignore_awaited)


async def call_through_forwarder(
    runner: PodmanRunner,
    client: RunnerClient,
    containers: tuple[StartedContainer, StartedContainer],
    gateway_url: str,
) -> tuple[str, str, list[str]]:
    """What a streamed call through the forwarder in the first of ``containers`` printed, what
    the second printed knocking on the forwarder's port, and the command lines the container's
    listing gives the process the forwarder reported as its own; the forwarder is stopped after."""
    turn, other = containers
    assert turn.address is not None
    async with contextlib.AsyncExitStack() as stack:
        launch = launch_in(turn.container_id, gateway_url)
        spawner = ContainerSpawner(client)
        forwarder = await start_forwarder(stack, spawner, CONTAINED_FORWARDING, launch)
        listed = await runner.list_processes(turn.container_id)
        called = await run_python(runner, turn.container_id, STREAMING_CLIENT, KIRO_URL)
        port = str(KIRO_MCP_PORT)
        knocked = await run_python(runner, other.container_id, KNOCK, turn.address, port)
    return called, knocked, [process.command for process in listed if process == forwarder]


async def test_a_kiro_turns_forwarder_streams_a_tool_call_to_the_gateway_on_its_loopback_alone(
    gateway_runner: tuple[PodmanRunner, str],
    test_podman: PodmanRun,
    scratch_dir: Path,
    tmp_path: Path,
) -> None:
    runner, runner_id = gateway_runner
    builder = PodmanRunner(test_podman.podman, runner_id, [str(scratch_dir)])
    workspace_id = uuid.uuid4().hex
    stand_in = f"stand-in-{runner_id}"
    labels = {TEST_LABEL: test_podman.run_id}
    context = scratch_dir / "tools"
    context.mkdir()
    socket_path = tmp_path / "r.sock"
    with owning_images(test_podman) as owner:
        tools = f"FROM scratch\nCOPY --from={read_busybox_image()} /bin/busybox {BUSYBOX}\n"
        (context / "Containerfile").write_text(label_dockerfile(tools, owner))
        try:
            async with served(socket_path, runner):
                sliced = await build_kiro_slice(builder, context, labels)
                target = GatewayTarget(stand_in, STAND_IN_PORT, workspace_id)
                url = await runner.ensure_gateway(target)
                egress = name_egress_network(runner_id)
                start_stand_in(test_podman, stand_in, egress, STREAMING_STAND_IN)
                spec = ContainerSpec(sliced, "root", (), {}, RunNetwork(workspace_id), None, labels)
                turn, other = await runner.start(spec), await runner.start(spec)
                client = RunnerClient(socket_path)
                called, knocked, reported = await call_through_forwarder(
                    runner, client, (turn, other), url
                )
                after = await run_python(runner, turn.container_id, GONE, str(KIRO_MCP_PORT))
        finally:
            podman(test_podman, *build_remove_arguments(OwnedKind.CONTAINER, (stand_in,)))
            await runner.remove_leftovers()
            for network in (
                name_run_network(runner_id, workspace_id),
                name_egress_network(runner_id),
            ):
                podman(test_podman, "network", "rm", "--force", network)

    answer = json.loads(called)
    assert (answer["first"], answer["rest"]) == ("data: first\n", "\ndata: second\n\n")
    assert answer["held"] >= HELD_SECONDS - 1
    assert knocked == "refused\n"
    assert after == "gone\n"
    [command] = reported
    assert " tcpsvd " in command
