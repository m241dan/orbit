import asyncio
import hashlib
import io
import os
import random
import subprocess
import uuid
import zipfile
from base64 import urlsafe_b64encode
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from ipaddress import IPv4Network
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.cleanups import enter_container
from orbit.agent.application.egress_refusals import (
    RunAddresses,
    build_refusal_reports,
)
from orbit.agent.application.gateway_link import GatewayLink, GatewayPolicy, GatewayRoute
from orbit.agent.application.ports import RefusalReports, Reply, RunningProcess, RuntimeFailed
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.containers import WORKSPACE_LABEL, BuildSpec, ContainerSpec, RunNetwork
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.runner_networks import (
    PROXY_PORT,
    GatewaySettings,
    name_egress_network,
    name_gateway,
    name_run_network,
)
from orbit.agent.domain.runner_rules import OwnedKind, build_remove_arguments
from orbit.agent.domain.turn_specs import ROLE_LABEL, TASK_LABEL
from orbit.agent.external.mcp_host import McpHost
from orbit.agent.external.podman_runner import PodmanRunner, RunnerSettings
from orbit.agent.external.runner_client import RunnerClient
from orbit.execution import ignore_awaited, ignore_change
from orbit.tracing import AttributeKey, SpanName
from tests.gateway_images import PYTHON, write_gateway_context
from tests.real_podman import (
    IMAGE,
    TEST_LABEL,
    ImageOwner,
    PodmanRun,
    build_env,
    find_upstream_host,
    label_dockerfile,
    list_owned_images,
    needs_podman,
    needs_podman_userns,
    needs_upstream,
    owning_images,
)
from tests.runner_sockets import served
from tests.telemetry_helpers import Traced
from tests.waiting import eventually, eventually_awaited

BUILD_WAIT = 600

WAIT = 60

pytestmark = [pytest.mark.podman, needs_podman, pytest.mark.timeout(2 * BUILD_WAIT + 4 * WAIT)]

UPSTREAM_HOST = find_upstream_host(os.environ) or "orbit"

TOKEN = "gateway-report-token"

ALLOWED = "pypi.org"

ALLOWED_URL = f"https://{ALLOWED}/"

REFUSED = "example.org"

REFUSED_URL = f"https://{REFUSED}/"

TASK_ID = "T-egress"

CURL_DOCKERFILE = f"""\
FROM {IMAGE}
RUN apt-get update \\
    && apt-get install --yes --no-install-recommends curl ca-certificates \\
    && rm -rf /var/lib/apt/lists/*
"""

CURL_FORMAT = "%{http_connect} %{http_code}"

PROXY_PROBE = f"import socket; socket.create_connection(('127.0.0.1', {PROXY_PORT})).close()"

MIRROR_PORT = 443

MIRROR = f"""\
import functools, http.server, ssl
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain("mirror.pem", "mirror.key")
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory="site")
server = http.server.ThreadingHTTPServer(("0.0.0.0", {MIRROR_PORT}), handler)
server.socket = context.wrap_socket(server.socket, server_side=True)
server.serve_forever()
"""

MIRROR_PROBE = f"import socket; socket.create_connection(('127.0.0.1', {MIRROR_PORT})).close()"

PACKAGE = "tiny"

WHEEL = f"{PACKAGE}-0.1-py3-none-any.whl"

PIP_DOCKERFILE = f"""\
FROM {PYTHON}
ARG PIP_INDEX_URL
COPY mirror-ca.pem /mirror-ca.pem
RUN pip install --no-cache-dir --disable-pip-version-check --retries 0 -vv \\
    --cert /mirror-ca.pem --index-url "$PIP_INDEX_URL" {PACKAGE}
"""


@dataclass(frozen=True)
class Fetched:
    status: int
    connect: str
    answer: str


@dataclass
class Rig:
    run: PodmanRun
    runner_id: str
    runtime: RunnerClient
    addresses: RunAddresses
    host_url: str
    traced: Traced
    reported: list[tuple[str, str]]
    owner: ImageOwner
    workspaces: list[str] = field(default_factory=list)


async def answer_nothing(token: str, tool: str, arguments: dict[str, Any]) -> Reply:
    return Reply("")


def podman(run: PodmanRun, *arguments: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [*run.podman, *arguments], env=build_env(run.home), capture_output=True, timeout=BUILD_WAIT
    )


async def clean_up(rig: Rig, podman_runner: PodmanRunner) -> None:
    """Remove what ``rig``'s runner left: its containers, then its networks, each removed though an
    earlier removal fails; the images built go as ``rig``'s owner ends."""
    networks = [name_run_network(rig.runner_id, workspace) for workspace in rig.workspaces]
    try:
        await podman_runner.remove_leftovers()
    finally:
        for network in (*networks, name_egress_network(rig.runner_id)):
            podman(rig.run, "network", "rm", "--force", network)


@asynccontextmanager
async def rigged(run: PodmanRun, scratch: Path) -> AsyncIterator[Rig]:
    """A runner of its own serving ``run`` from a socket in ``scratch``, with a gateway image built
    for it, and Orbit's MCP host taking its refusal reports; what it started and built is removed
    when the block ends."""
    runner_id = f"test{uuid.uuid4().hex[:12]}"
    builder = PodmanRunner(run.podman, runner_id, [str(scratch)])
    labels = {TEST_LABEL: run.run_id}
    socket_path = scratch / "r.sock"
    addresses = RunAddresses()
    traced = Traced()
    reported: list[tuple[str, str]] = []
    reports = build_refusal_reports(TOKEN, traced.telemetry, addresses)

    def record(client_address: str, host: str) -> None:
        reported.append((client_address, host))
        reports.record(client_address, host)

    host = McpHost("0.0.0.0", RefusalReports(TOKEN, record))
    runtime = RunnerClient(socket_path)
    with owning_images(run) as owner:
        write_gateway_context(scratch / "gateway", owner)
        gateway = await builder.build(
            BuildSpec(str(scratch / "gateway"), "Containerfile", None, labels), ignore_awaited
        )
        pool = IPv4Network(f"10.{random.randrange(214, 250)}.0.0/16")
        podman_runner = PodmanRunner(
            run.podman,
            runner_id,
            [str(scratch)],
            RunnerSettings(gateway=GatewaySettings(gateway, pool)),
        )
        async with AsyncExitStack() as cleanup:
            host_url = await host.start(answer_nothing)
            cleanup.push_async_callback(host.stop)
            rig = Rig(run, runner_id, runtime, addresses, host_url, traced, reported, owner)
            cleanup.push_async_callback(clean_up, rig, podman_runner)
            await cleanup.enter_async_context(served(socket_path, podman_runner))
            yield rig


async def find_route(rig: Rig, settings: HabitatSettings) -> tuple[str, GatewayRoute]:
    workspace_id = uuid.uuid4().hex[:12]
    rig.workspaces.append(workspace_id)
    policy = GatewayPolicy(settings, None, TOKEN)
    link = GatewayLink(rig.runtime, UPSTREAM_HOST, workspace_id, policy)
    route = await link.find_route(rig.host_url)
    await eventually_awaited(lambda: is_proxying(rig), timeout=WAIT, poll=0.5)
    return workspace_id, route


async def is_proxying(rig: Rig) -> bool:
    listening = await asyncio.to_thread(
        podman, rig.run, "exec", name_gateway(rig.runner_id), "python", "-c", PROXY_PROBE
    )
    return listening.returncode == 0


async def build_curl_image(rig: Rig, context: Path) -> str:
    """The id of the image built from :data:`CURL_DOCKERFILE` in ``context``; skips the test when it
    can't be built, as without a network."""
    (context / "Dockerfile").write_text(label_dockerfile(CURL_DOCKERFILE, rig.owner))
    spec = BuildSpec(str(context), "Dockerfile", None, {TEST_LABEL: rig.run.run_id})
    try:
        return await rig.runtime.build(spec, ignore_change)
    except RuntimeFailed as error:
        pytest.skip(f"the test Podman couldn't build the curl image: {error}")


@asynccontextmanager
async def running(
    rig: Rig, image: str, workspace_id: str, route: GatewayRoute
) -> AsyncIterator[str]:
    labels = {
        TEST_LABEL: rig.run.run_id,
        WORKSPACE_LABEL: workspace_id,
        TASK_LABEL: TASK_ID,
        ROLE_LABEL: "coder",
    }
    spec = ContainerSpec(image, "root", (), route.env, RunNetwork(workspace_id), None, labels)
    async with enter_container(RunSite(rig.runtime, addresses=rig.addresses), spec) as container_id:
        yield container_id


async def read_all(process: RunningProcess) -> tuple[int, str]:
    output, _ = await asyncio.wait_for(process.communicate(), WAIT)
    return await process.wait(), output.decode()


async def fetch(
    rig: Rig, container_id: str, env: dict[str, str], url: str, *options: str
) -> Fetched:
    command = ["curl", "-sS", "-o", "/dev/null", "--max-time", "20", "-w", CURL_FORMAT, *options]
    async with rig.runtime.spawn(container_id, [*command, url], "/", env) as process:
        status, output = await read_all(process)
    connect, _, answer = output.partition(" ")
    return Fetched(status, connect, answer)


def skip_unless_reachable(rig: Rig, image: str, url: str) -> None:
    reached = podman(
        rig.run,
        "run",
        "--rm",
        "--label",
        f"{TEST_LABEL}={rig.run.run_id}",
        "--network",
        "bridge",
        image,
        "curl",
        "-sS",
        "-o",
        "/dev/null",
        "--max-time",
        "20",
        url,
    )
    if reached.returncode != 0:
        pytest.skip(f"the test Podman can't reach {url}: {reached.stderr.decode().strip()}")


def is_reached(fetched: Fetched) -> bool:
    return fetched.connect == "200" and fetched.answer != "000"


@asynccontextmanager
async def curling(
    run: PodmanRun, scratch: Path, settings: HabitatSettings
) -> AsyncIterator[tuple[Rig, str, dict[str, str]]]:
    async with rigged(run, scratch) as rig:
        (scratch / "curl").mkdir()
        image = await build_curl_image(rig, scratch / "curl")
        skip_unless_reachable(rig, image, ALLOWED_URL)
        skip_unless_reachable(rig, image, REFUSED_URL)
        workspace_id, route = await find_route(rig, settings)
        async with running(rig, image, workspace_id, route) as container_id:
            yield rig, container_id, dict(route.env)


@pytest.mark.podman_userns
@needs_podman_userns
@needs_upstream
async def test_in_allow_list_a_run_reaches_an_allowed_host_alone_and_its_refusals_are_recorded(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    settings = HabitatSettings(network="allow-list")
    async with curling(test_podman, scratch_dir, settings) as (rig, container_id, env):
        allowed = await fetch(rig, container_id, env, ALLOWED_URL)
        refused = await fetch(rig, container_id, env, REFUSED_URL)
        direct = await fetch(rig, container_id, env, ALLOWED_URL, "--noproxy", "*")
        await eventually(
            lambda: any(host == REFUSED for _, host in rig.reported), timeout=WAIT, poll=0.2
        )

    assert is_reached(allowed)
    assert refused.status != 0
    assert refused.connect == "403"
    assert direct.status != 0
    assert direct.answer == "000"
    [span] = [
        span
        for span in rig.traced.spans(SpanName.EGRESS_REFUSAL)
        if dict(span.attributes or {}).get(AttributeKey.EGRESS_HOST) == REFUSED
    ]
    attributes = dict(span.attributes or {})
    assert attributes[AttributeKey.TASK_ID] == TASK_ID
    assert attributes[AttributeKey.ROLE] == "coder"


async def test_in_open_a_run_reaches_any_host_through_the_proxy(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    settings = HabitatSettings(network="open")
    async with curling(test_podman, scratch_dir, settings) as (rig, container_id, env):
        allowed = await fetch(rig, container_id, env, ALLOWED_URL)
        other = await fetch(rig, container_id, env, REFUSED_URL)

    assert is_reached(allowed)
    assert is_reached(other)


def write_certificate(directory: Path, host: str) -> None:
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            f"/CN={host}",
            "-addext",
            f"subjectAltName=DNS:{host}",
            "-keyout",
            str(directory / "mirror.key"),
            "-out",
            str(directory / "mirror.pem"),
        ],
        capture_output=True,
        check=True,
        timeout=WAIT,
    )
    (directory / "mirror.key").chmod(0o644)


def build_wheel() -> bytes:
    info = f"{PACKAGE}-0.1.dist-info"
    files = {
        f"{PACKAGE}.py": b"",
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {PACKAGE}\nVersion: 0.1\n".encode(),
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: orbit-tests\n"
        b"Root-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = "".join(
        f"{name},sha256={urlsafe_b64encode(hashlib.sha256(body).digest()).decode().rstrip('=')}"
        f",{len(body)}\n"
        for name, body in files.items()
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as wheel:
        for name, body in {
            **files,
            f"{info}/RECORD": f"{record}{info}/RECORD,,\n".encode(),
        }.items():
            wheel.writestr(name, body)
    return buffer.getvalue()


def write_mirror_site(directory: Path) -> None:
    wheel = build_wheel()
    digest = hashlib.sha256(wheel).hexdigest()
    (directory / "files").mkdir(parents=True)
    (directory / "files" / WHEEL).write_bytes(wheel)
    (directory / "simple" / PACKAGE).mkdir(parents=True)
    (directory / "simple" / PACKAGE / "index.html").write_text(
        f'<a href="/files/{WHEEL}#sha256={digest}">{WHEEL}</a>\n'
    )


def start_mirror(rig: Rig, directory: Path, name: str) -> None:
    started = podman(
        rig.run,
        "run",
        "--detach",
        "--name",
        name,
        "--label",
        f"{TEST_LABEL}={rig.run.run_id}",
        "--network",
        name_egress_network(rig.runner_id),
        "--volume",
        f"{directory}:/mirror:ro",
        "--workdir",
        "/mirror",
        PYTHON,
        "python",
        "-c",
        MIRROR,
    )
    assert started.returncode == 0, started.stderr.decode()


async def is_serving(rig: Rig, name: str) -> bool:
    listening = await asyncio.to_thread(podman, rig.run, "exec", name, "python", "-c", MIRROR_PROBE)
    return listening.returncode == 0


async def await_mirror(rig: Rig, name: str) -> None:
    """Return once the stand-in mirror ``name`` listens; fails the test if it doesn't within
    :data:`WAIT` seconds."""
    try:
        await eventually_awaited(lambda: is_serving(rig, name), timeout=WAIT, poll=0.5)
    except TimeoutError:
        pytest.fail(f"The stand-in mirror {name} didn't listen on {MIRROR_PORT} within {WAIT} s")


async def build_habitat(rig: Rig, context: Path, workspace_id: str, args: dict[str, str]) -> str:
    """The id of the habitat built from :data:`PIP_DOCKERFILE` in ``context`` with ``args``. Raises
    :class:`RuntimeFailed`, holding the build's output, when it fails."""
    lines: list[str] = []
    spec = BuildSpec(
        str(context),
        "Dockerfile",
        None,
        {TEST_LABEL: rig.run.run_id, WORKSPACE_LABEL: workspace_id},
        RunNetwork(workspace_id),
        args,
    )
    try:
        image = await rig.runtime.build(spec, lines.append)
    except RuntimeFailed as error:
        raise RuntimeFailed(f"{error}\n" + "\n".join(lines)) from error
    return image


@asynccontextmanager
async def mirrored(
    run: PodmanRun, scratch: Path
) -> AsyncIterator[tuple[Rig, Path, str, GatewayRoute]]:
    async with rigged(run, scratch) as rig:
        mirror = f"mirror-{rig.runner_id}"
        site = scratch / "mirror"
        site.mkdir()
        write_certificate(site, mirror)
        write_mirror_site(site / "site")
        context = scratch / "habitat"
        context.mkdir()
        (context / "mirror-ca.pem").write_text((site / "mirror.pem").read_text())
        (context / "Dockerfile").write_text(label_dockerfile(PIP_DOCKERFILE, rig.owner))
        settings = HabitatSettings(
            network="mirrors-only",
            mirror_hosts=(mirror,),
            mirror_env={"PIP_INDEX_URL": f"https://{mirror}/simple/"},
        )
        workspace_id, route = await find_route(rig, settings)
        try:
            start_mirror(rig, site, mirror)
            await await_mirror(rig, mirror)
            yield rig, context, workspace_id, route
        finally:
            podman(run, *build_remove_arguments(OwnedKind.CONTAINER, (mirror,)))


async def test_in_mirrors_only_a_build_installs_from_a_mirror_mirror_env_names(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    async with mirrored(test_podman, scratch_dir) as (rig, context, workspace_id, route):
        image = await build_habitat(rig, context, workspace_id, dict(route.env))

    assert image


async def test_in_mirrors_only_a_build_installing_from_pypi_fails(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    async with mirrored(test_podman, scratch_dir) as (rig, context, workspace_id, route):
        args = {**route.env, "PIP_INDEX_URL": "https://pypi.org/simple/"}
        with pytest.raises(RuntimeFailed) as failed:
            await build_habitat(rig, context, workspace_id, args)

    assert "Tunnel connection failed: 403" in str(failed.value)
    assert list_owned_images(test_podman, rig.owner) == []
