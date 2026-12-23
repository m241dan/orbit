"""The runner's client over a real Unix socket, against ``serve_runner`` with its
``PodmanRunner`` running the stand-in ``podman`` of ``tests/fake_podman.py``, or against a
stand-in runner answering what a real one never would."""

import asyncio
import json
import signal
import socket
import sys
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import replace
from ipaddress import IPv4Network
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import (
    ASYNCIO_STREAM_LIMIT,
    ContainerInfo,
    RunningProcess,
    RuntimeFailed,
    StartedPod,
)
from orbit.agent.domain.containers import (
    RUNNER_LABEL,
    BindMount,
    BuildSpec,
    ContainerKind,
    ContainerSpec,
    RunNetwork,
)
from orbit.agent.domain.egress import EgressList, GatewayAllowances, NetworkEgress
from orbit.agent.domain.habitat_proofs import ProofMounts, StepRun, build_proof_spec
from orbit.agent.domain.habitat_settings import (
    HabitatSettings,
    ImageSettings,
    NetworkMode,
    find_memory_limit,
)
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.registries_conf import (
    RegistryPlan,
    build_registry_plan,
    render_registry_plan,
)
from orbit.agent.domain.runner_networks import GatewaySettings, GatewayTarget
from orbit.agent.domain.runner_rules import (
    build_home_file_arguments,
    build_pod_create_arguments,
    build_pod_run_arguments,
    build_slice_dockerfile,
)
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external.gateway_wire import parse_allowances
from orbit.agent.external.podman_runner import PodmanRunner, RunnerSettings
from orbit.agent.external.runner_client import END_WAIT, RunnerClient, RunnerProcess
from orbit.agent.external.runner_server import REMOTE_REGISTRIES, STOPPING, LocalRegistries
from orbit.agent.external.runner_wire import (
    CHUNK,
    MAX_LINE,
    BuiltFrame,
    ClientFrame,
    CloseStdinFrame,
    ExitedFrame,
    RefusedFrame,
    StderrFrame,
    StdinFrame,
    StdoutFrame,
    encode_frame,
    parse_client_frame,
)
from orbit.execution.cancelling import stop
from tests.runner_sockets import WAIT, find_no_capacity, served
from tests.waiting import eventually, never_awaited

FAKE_PODMAN = Path(__file__).parent / "fake_podman.py"

RUNNER_ID = "testrunner"

OWN = {"Id": "own", "Image": "debian", "Labels": {RUNNER_LABEL: RUNNER_ID}, "State": "running"}
"""A container ``ps`` lists carrying the runner's label."""

SPEC = ContainerSpec(
    image="debian",
    user="root",
    binds=(),
    env={},
    network="none",
    memory=None,
    labels={},
)
"""A spec the runner accepts."""


def make_runner(
    tmp_path: Path, scenario: Mapping[str, Any], roots: tuple[Path, ...] = (), owner_id: int = 0
) -> tuple[PodmanRunner, Path]:
    """A runner whose Podman is the stand-in answering ``scenario``, ``ps`` listing its own
    container unless the scenario says otherwise, binding from ``roots``, its roots owned by
    ``owner_id``, and the scenario's path."""
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps({"ps": listing(OWN), **scenario}))
    podman = (sys.executable, str(FAKE_PODMAN), str(scenario_path))
    return PodmanRunner(
        podman, RUNNER_ID, [str(root) for root in roots], RunnerSettings(owner_id)
    ), scenario_path


def listing(*containers: Mapping[str, Any]) -> dict[str, Any]:
    """The answer of a ``ps`` listing ``containers``."""
    return {"stdout": json.dumps(list(containers))}


def calls(scenario_path: Path) -> list[list[str]]:
    """The arguments of the calls the stand-in recorded, oldest first."""
    path = Path(f"{scenario_path}.calls")
    if not path.exists():
        return []
    return [json.loads(line)["argv"] for line in path.read_text().splitlines()]


def recorded_builds(scenario_path: Path) -> list[dict[str, Any]]:
    """The ``build`` calls the stand-in recorded, oldest first, each with its Dockerfile's
    text."""
    path = Path(f"{scenario_path}.calls")
    records = [json.loads(line) for line in path.read_text().splitlines()]
    return [record for record in records if record["argv"][0] == "build"]


def is_started(scenario_path: Path) -> bool:
    """Whether the stand-in has started a command in the container."""
    return any(a[:2] == ["exec", "--interactive"] for a in calls(scenario_path))


def is_kill(arguments: list[str]) -> bool:
    """Whether ``arguments`` deliver SIGKILL to a command in the container."""
    return arguments[:2] == ["exec", "own"] and str(signal.SIGKILL.value) in arguments


async def test_start_returns_the_containers_id(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        container_id = (await RunnerClient(socket_path).start(SPEC)).container_id

    assert container_id == "abc123"


async def test_start_on_a_run_network_carries_it(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).start(replace(SPEC, network=RunNetwork("w1")))

    [run] = [argv for argv in calls(scenario) if argv[0] == "run"]
    assert "orbit-run-testrunner-w1" in run


async def test_gateway_returns_the_url_runs_reach_orbit_at(tmp_path: Path) -> None:
    _, scenario = make_runner(tmp_path, {"network ls": {"stdout": "[]"}, "ps": listing()})
    podman = (sys.executable, str(FAKE_PODMAN), str(scenario))
    runner = PodmanRunner(
        podman, RUNNER_ID, [], RunnerSettings(gateway=GatewaySettings("localhost/orbit"))
    )
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        url = await RunnerClient(socket_path).ensure_gateway(GatewayTarget("orbit", 18779, "w1"))

    assert url == "http://orbit-gateway-testrunner:8080/mcp"
    [run] = [argv for argv in calls(scenario) if argv[0] == "run"]
    assert run[run.index("--upstream") + 1] == "http://orbit:18779/mcp"


async def test_gateway_hands_the_runner_the_list_and_token_it_writes_into_the_gateway(
    tmp_path: Path,
) -> None:
    _, scenario = make_runner(tmp_path, {"network ls": {"stdout": "[]"}, "ps": listing()})
    podman = (sys.executable, str(FAKE_PODMAN), str(scenario))
    runner = PodmanRunner(
        podman, RUNNER_ID, [], RunnerSettings(gateway=GatewaySettings("localhost/orbit"))
    )
    socket_path = tmp_path / "r.sock"
    allowed = EgressList(frozenset({"api.anthropic.com", "mirror.lan"}), frozenset({"mirror.lan"}))

    async with served(socket_path, runner):
        await RunnerClient(socket_path).ensure_gateway(
            GatewayTarget("orbit", 18779, "w1", allowed, "tok")
        )

    [written] = [json.loads(line) for line in Path(f"{scenario}.stdin").read_text().splitlines()]
    assert parse_allowances(written["stdin"].encode()) == GatewayAllowances(
        "tok", (NetworkEgress(IPv4Network("10.213.1.0/24"), "w1", allowed),)
    )


async def test_a_gateway_the_runner_refuses_fails_with_its_reason(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match=r"The runner refused: .*--gateway-image"):
            await RunnerClient(socket_path).ensure_gateway(GatewayTarget("orbit", 18779, "w1"))


async def test_remove_network_removes_the_workspaces_run_network(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing()})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).remove_network("w1")

    assert calls(scenario)[-1] == ["network", "rm", "orbit-run-testrunner-w1"]


async def test_a_network_removal_the_runner_refuses_fails_with_its_reason(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        before = calls(scenario)
        with pytest.raises(RuntimeFailed, match=r"The runner refused: .*workspace id"):
            await RunnerClient(socket_path).remove_network("../w1")

    assert calls(scenario) == before


async def test_find_capacity_answers_the_memory_the_runner_can_give(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner, lambda: convert_megabytes(6000)):
        assert await RunnerClient(socket_path).find_capacity() == convert_megabytes(6000)


async def test_a_runner_that_cant_find_its_capacity_fails_saying_so(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="can't tell how much memory it can give"):
            await RunnerClient(socket_path).find_capacity()


@pytest.mark.parametrize("mode", ["allow-list", "mirrors-only"])
async def test_configure_registries_has_the_runner_write_the_drop_in_images_render_to(
    tmp_path: Path, mode: NetworkMode
) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path, drop_in = tmp_path / "r.sock", tmp_path / "90-orbit.conf"
    images = ImageSettings(mirrors={"docker.io": ("mirror.example.com/docker", "m2:5000")})

    async with served(socket_path, runner, find_no_capacity, LocalRegistries(drop_in)):
        await RunnerClient(socket_path).configure_registries(build_registry_plan(images, mode))

    assert drop_in.read_text() == render_registry_plan(build_registry_plan(images, mode))


async def test_configure_registries_naming_what_isnt_a_registry_fails_with_its_refusal(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path, drop_in = tmp_path / "r.sock", tmp_path / "90-orbit.conf"
    plan = RegistryPlan({"docker.io": ("https://m.example.com",)})

    async with served(socket_path, runner, find_no_capacity, LocalRegistries(drop_in)):
        with pytest.raises(RuntimeFailed, match=r"'https://m\.example\.com' isn't a registry"):
            await RunnerClient(socket_path).configure_registries(plan)

    assert not drop_in.exists()


async def test_configure_registries_on_a_remote_podmans_runner_fails_with_its_refusal(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match=f"^The runner refused: {REMOTE_REGISTRIES}$"):
            await RunnerClient(socket_path).configure_registries(RegistryPlan())


@pytest.mark.parametrize(("memory_mb", "limits"), [(4096, [["--memory", "4096m"]]), (0, [])])
async def test_a_step_container_runs_with_the_habitats_memory_limit(
    memory_mb: int, limits: list[list[str]], tmp_path: Path
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, (root,))
    socket_path = tmp_path / "r.sock"
    settings = HabitatSettings(memory_mb=memory_mb)
    mounts = ProofMounts(str(root), str(root), "overlay")
    step_run = StepRun("w1", "serve-1", find_memory_limit(settings))
    spec = build_proof_spec(step_run, "debian", mounts)

    async with served(socket_path, runner):
        await RunnerClient(socket_path).start(spec)

    [run] = [a for a in calls(scenario) if a[0] == "run"]
    assert [run[index : index + 2] for index, a in enumerate(run) if a == "--memory"] == limits


async def test_start_carries_the_specs_binds_env_limits_and_labels(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, (root,))
    socket_path = tmp_path / "r.sock"
    spec = ContainerSpec(
        image="debian",
        user="root",
        binds=(BindMount(str(root), "/work", "read-only"),),
        env={"A": "b"},
        network="none",
        memory=convert_megabytes(512),
        labels={"kind": "turn"},
    )

    async with served(socket_path, runner):
        await RunnerClient(socket_path).start(spec)

    [run] = [a for a in calls(scenario) if a[0] == "run"]
    assert f"type=bind,src={root},dst=/work,ro" in run
    assert "A=b" in run
    assert "kind=turn" in run
    assert "none" in run


async def test_start_carries_the_specs_home_files_into_the_started_container(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).start(
            replace(SPEC, home_files={".claude/settings.json": "{}"})
        )

    [written] = [json.loads(line) for line in Path(f"{scenario}.stdin").read_text().splitlines()]
    assert written["argv"][-1] == ".claude/settings.json"
    assert written["stdin"] == "{}"


async def test_a_mapped_spec_runs_as_1000_with_the_maps_to_the_runners_owner(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, owner_id=1001)
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).start(replace(SPEC, identity="mapped"))

    [run] = [a for a in calls(scenario) if a[0] == "run"]
    assert run[run.index("--user") + 1] == "1000:1000"
    assert [run[index + 1] for index, word in enumerate(run) if word == "--uidmap"] == [
        "0:1:1000",
        "1000:1001:1",
        "1001:1002:64535",
    ]


async def test_an_image_spec_runs_as_its_own_user_with_no_maps(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, owner_id=1001)
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).start(SPEC)

    [run] = [a for a in calls(scenario) if a[0] == "run"]
    assert run[run.index("--user") + 1] == "root"
    assert {"--uidmap", "--gidmap"}.isdisjoint(run)


async def test_a_spec_binding_outside_the_roots_fails_with_the_runners_reason(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    runner, _ = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, (root,))
    socket_path = tmp_path / "r.sock"
    spec = ContainerSpec(
        image="debian",
        user="root",
        binds=(BindMount(str(tmp_path), "/work", "writable"),),
        env={},
        network="none",
        memory=None,
        labels={},
    )

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="refused") as raised:
            await RunnerClient(socket_path).start(spec)

    assert "outside the runner's roots" in str(raised.value)


async def test_podman_failing_fails_with_its_message(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"run": {"exit": 125, "stderr": "no such image"}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="no such image"):
            await RunnerClient(socket_path).start(SPEC)


async def test_list_containers_returns_what_ps_lists(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        infos = await RunnerClient(socket_path).list_containers({})

    assert infos == [ContainerInfo("own", "debian", {RUNNER_LABEL: RUNNER_ID}, "running")]


async def test_list_containers_returns_only_the_containers_carrying_the_labels(
    tmp_path: Path,
) -> None:
    turn = {**OWN, "Id": "turn", "Labels": {RUNNER_LABEL: RUNNER_ID, "kind": "turn"}}
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN, turn)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        infos = await RunnerClient(socket_path).list_containers({"kind": "turn"})

    assert [info.id for info in infos] == ["turn"]
    assert any(a[0] == "ps" and "label=kind=turn" in a for a in calls(scenario))


async def test_prune_removes_the_containers_carrying_the_labels(tmp_path: Path) -> None:
    turn = {**OWN, "Id": "turn", "Labels": {RUNNER_LABEL: RUNNER_ID, "kind": "turn"}}
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN, turn)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).prune({"kind": "turn"})

    assert any(a[0] == "ps" and "label=kind=turn" in a for a in calls(scenario))
    assert [a for a in calls(scenario) if a[0] == "rm"][-1] == ["rm", "--force", "turn"]


async def test_a_prune_the_runner_refuses_fails_as_refused(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="refused"):
            await RunnerClient(socket_path).prune({RUNNER_LABEL: "other"})


async def test_stop_removes_the_container(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).stop("own")

    assert ["rm", "--force", "own"] in calls(scenario)


async def test_stopping_another_runners_container_fails_as_refused(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="refused"):
            await RunnerClient(socket_path).stop("theirs")


async def test_processes_returns_the_containers_processes(tmp_path: Path) -> None:
    stats = "9 (sleep) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 900 1000 200\n"
    runner, _ = make_runner(tmp_path, {"exec": {"stdout": stats}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        processes = await RunnerClient(socket_path).list_processes("own")

    assert processes == frozenset({ProcessIdentity(9, 900)})


async def test_processes_of_another_runners_container_fails_as_refused(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="refused"):
            await RunnerClient(socket_path).list_processes("theirs")


async def test_a_path_nothing_listens_on_fails_naming_it(tmp_path: Path) -> None:
    socket_path = tmp_path / "missing.sock"

    with pytest.raises(RuntimeFailed, match="isn't answering") as raised:
        await RunnerClient(socket_path).list_containers({})

    assert str(socket_path) in str(raised.value)


async def test_a_socket_nothing_accepts_on_fails_naming_it(tmp_path: Path) -> None:
    socket_path = tmp_path / "stale.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as bound:
        bound.bind(str(socket_path))

        with pytest.raises(RuntimeFailed, match="isn't answering") as raised:
            await RunnerClient(socket_path).stop("own")

    assert str(socket_path) in str(raised.value)


async def test_spawn_relays_stdin_to_stdout_and_waits_for_the_status(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"exec": {}})
    socket_path = tmp_path / "r.sock"

    async with (
        served(socket_path, runner),
        RunnerClient(socket_path).spawn("own", ["cat"], "/", {}) as process,
    ):
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(b"hi\n")
        await process.stdin.drain()
        process.stdin.close()
        line = await asyncio.wait_for(process.stdout.readline(), WAIT)
        status = await asyncio.wait_for(process.wait(), WAIT)

    assert (line, status, process.returncode) == (b"hi\n", 0, 0)


async def test_spawn_runs_the_command_in_its_cwd_with_its_env(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"exec": {}})
    socket_path = tmp_path / "r.sock"

    async with (
        served(socket_path, runner),
        RunnerClient(socket_path).spawn("own", ["cat"], "/work", {"NAME": "value"}) as process,
    ):
        await asyncio.wait_for(process.communicate(), WAIT)

    [run] = [a for a in calls(scenario) if a[:2] == ["exec", "--interactive"]]
    assert run[run.index("--workdir") + 1] == "/work"
    assert "NAME=value" in run


async def test_stdin_larger_than_a_frame_reaches_the_command_whole(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"exec": {}})
    socket_path = tmp_path / "r.sock"
    data = bytes(range(256)) * (2 * CHUNK // 256) + b"end"

    async with (
        served(socket_path, runner),
        RunnerClient(socket_path).spawn("own", ["cat"], "/", {}) as process,
    ):
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(data)
        process.stdin.close()
        process.stdin.close()
        process.stdin.write(b"late")
        output = await asyncio.wait_for(process.stdout.read(), WAIT)

    assert output == data


async def test_communicate_gives_stdout_and_stderr_apart(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"exec": {"local": True}})
    socket_path = tmp_path / "r.sock"
    command = ["sh", "-c", "echo out; echo err >&2; exit 2"]

    async with (
        served(socket_path, runner),
        RunnerClient(socket_path).spawn("own", command, "/", {}) as process,
    ):
        output = await asyncio.wait_for(process.communicate(), WAIT)

    assert output == (b"out\n", b"err\n")
    assert process.returncode == 2


async def test_leaving_the_block_while_the_command_runs_kills_it(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"exec": {"hang": True}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        async with RunnerClient(socket_path).spawn("own", ["cat"], "/", {}) as process:
            await eventually(lambda: is_started(scenario), timeout=WAIT)
        killed = any(map(is_kill, calls(scenario)))

    assert killed
    assert process.returncode is None


async def test_a_signal_sent_reaches_the_command(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"exec": {"hang": True}})
    socket_path = tmp_path / "r.sock"
    term = str(signal.SIGTERM.value)

    def is_delivered() -> bool:
        return any(a[:2] == ["exec", "own"] and a[5:6] == [term] for a in calls(scenario))

    async with (
        served(socket_path, runner),
        RunnerClient(socket_path).spawn("own", ["cat"], "/", {}) as process,
    ):
        await eventually(lambda: is_started(scenario), timeout=WAIT)
        process.send_signal(signal.SIGTERM)
        await eventually(is_delivered, timeout=WAIT)


async def test_a_command_the_runner_refuses_fails_its_wait(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with (
        served(socket_path, runner),
        RunnerClient(socket_path).spawn("theirs", ["cat"], "/", {}) as process,
    ):
        with pytest.raises(RuntimeFailed, match="refused"):
            await asyncio.wait_for(process.wait(), WAIT)
        assert process.stdout is not None
        assert await process.stdout.read() == b""

    assert process.returncode is None


async def test_the_runner_failing_a_command_fails_its_communicate(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"exec": {"hang": True}})
    socket_path = tmp_path / "r.sock"

    async with (
        served(socket_path, runner) as serving,
        RunnerClient(socket_path).spawn("own", ["cat"], "/", {}) as process,
    ):
        await eventually(lambda: is_started(scenario), timeout=WAIT)
        await stop(serving)
        with pytest.raises(RuntimeFailed, match=STOPPING):
            await asyncio.wait_for(process.communicate(), WAIT)


async def test_spawning_where_nothing_listens_fails_naming_the_path(tmp_path: Path) -> None:
    socket_path = tmp_path / "missing.sock"

    with pytest.raises(RuntimeFailed, match="isn't answering"):
        async with RunnerClient(socket_path).spawn("own", ["cat"], "/", {}):
            pass


@asynccontextmanager
async def answering(socket_path: Path, answer: bytes) -> AsyncIterator[None]:
    """A stand-in runner on ``socket_path`` that reads each request's first line, sends
    ``answer`` and closes the connection."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readline()
        writer.write(answer)
        await writer.drain()
        writer.close()

    server = await asyncio.start_unix_server(handle, str(socket_path))
    try:
        yield
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.parametrize(
    ("answer", "named"),
    [
        (b"", "without answering"),
        (b'{"frame": "done"}\n', "done"),
        (b'{"frame": "nonsense"}\n', "isn't one of its frames"),
        (b"x" * (MAX_LINE + 1) + b"\n", "Lost the runner"),
    ],
    ids=["nothing", "wrong frame", "not a frame", "too long"],
)
async def test_an_answer_that_isnt_the_requests_outcome_fails(
    tmp_path: Path, answer: bytes, named: str
) -> None:
    socket_path = tmp_path / "r.sock"

    async with answering(socket_path, answer):
        with pytest.raises(RuntimeFailed, match=named):
            await RunnerClient(socket_path).start(SPEC)


@pytest.mark.parametrize(
    ("answer", "named"),
    [
        (b"", "before the command exited"),
        (b'{"frame": "started", "container_id": "c"}\n', "started"),
    ],
    ids=["nothing", "wrong frame"],
)
async def test_a_session_ending_without_an_exit_status_fails_its_wait(
    tmp_path: Path, answer: bytes, named: str
) -> None:
    socket_path = tmp_path / "r.sock"

    async with (
        answering(socket_path, answer),
        RunnerClient(socket_path).spawn("own", ["cat"], "/", {}) as process,
    ):
        with pytest.raises(RuntimeFailed, match=named):
            await asyncio.wait_for(process.wait(), WAIT)


@asynccontextmanager
async def recording(socket_path: Path) -> AsyncIterator[list[ClientFrame]]:
    """A stand-in runner on ``socket_path`` that records the frames an ``exec`` session sends
    until its stdin closes, then exits with status 0."""
    frames: list[ClientFrame] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readline()
        while not any(isinstance(frame, CloseStdinFrame) for frame in frames):
            frame = parse_client_frame(await reader.readline())
            assert not isinstance(frame, RefusedFrame)
            frames.append(frame)
        writer.write(encode_frame(ExitedFrame(frame="exited", status=0)))
        await writer.drain()
        await reader.read()
        writer.close()

    server = await asyncio.start_unix_server(handle, str(socket_path), limit=MAX_LINE)
    try:
        yield frames
    finally:
        server.close()
        await server.wait_closed()


async def test_stdin_is_sent_in_frames_of_at_most_a_chunk(tmp_path: Path) -> None:
    socket_path = tmp_path / "r.sock"
    data = bytes(range(256)) * (2 * CHUNK // 256) + b"end"

    async with (
        recording(socket_path) as frames,
        RunnerClient(socket_path).spawn("own", ["cat"], "/", {}) as process,
    ):
        assert process.stdin is not None
        process.stdin.write(data)
        process.stdin.close()
        await asyncio.wait_for(process.wait(), WAIT)

    chunks = [frame.data for frame in frames if isinstance(frame, StdinFrame)]
    assert max(map(len, chunks)) <= CHUNK
    assert b"".join(chunks) == data


async def test_a_signal_the_runner_doesnt_forward_is_refused_before_sending(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "r.sock"

    async with (
        recording(socket_path) as frames,
        RunnerClient(socket_path).spawn("own", ["cat"], "/", {}) as process,
    ):
        with pytest.raises(ValueError, match="forwards"):
            process.send_signal(signal.SIGSTOP)
        assert process.stdin is not None
        process.stdin.close()
        await asyncio.wait_for(process.wait(), WAIT)

    assert [frame.frame for frame in frames] == ["close_stdin"]


FLOOD = bytes(range(256)) * (CHUNK // 256)
"""One frame's worth of output a chatty stand-in sends again and again."""

FLOODS = 64
"""How many frames of ``FLOOD`` it sends: far more than the client's bound and the socket's
buffers hold together."""

HELD_BACK = 0.2
"""How long, in seconds, a flood is watched to see it held back: several times what sending it
all takes when the caller reads."""


class Flooding:
    """A stand-in runner's progress sending ``FLOODS`` frames of ``FLOOD`` to its client."""

    def __init__(self) -> None:
        self.sent = 0

    async def is_done(self) -> bool:
        """Whether every frame went out."""
        return self.sent == FLOODS


@asynccontextmanager
async def flooding(
    socket_path: Path, kind: type[StdoutFrame | StderrFrame] = StdoutFrame
) -> AsyncIterator[Flooding]:
    """A stand-in runner on ``socket_path`` that answers an ``exec`` with ``FLOODS`` frames of
    ``FLOOD`` of ``kind``, on stdout by default, draining after each, then exits with status 3;
    it aborts the connection, as a killed command's session ends, once the client ends its
    side."""
    flood = Flooding()

    def make_frame() -> StdoutFrame | StderrFrame:
        if kind is StderrFrame:
            return StderrFrame(frame="stderr", data=FLOOD)
        return StdoutFrame(frame="stdout", data=FLOOD)

    async def send(writer: asyncio.StreamWriter) -> None:
        for _ in range(FLOODS):
            writer.write(encode_frame(make_frame()))
            await writer.drain()
            flood.sent += 1
        writer.write(encode_frame(ExitedFrame(frame="exited", status=3)))
        await writer.drain()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readline()
        sending = asyncio.create_task(send(writer))
        await reader.read()
        await stop(sending)
        writer.transport.abort()

    server = await asyncio.start_unix_server(handle, str(socket_path))
    try:
        yield flood
    finally:
        server.close()
        await server.wait_closed()


async def test_output_the_caller_doesnt_read_holds_the_runner_back(tmp_path: Path) -> None:
    socket_path = tmp_path / "r.sock"

    async with (
        flooding(socket_path) as flood,
        RunnerClient(socket_path).spawn("own", ["yes"], "/", {}) as process,
    ):
        await eventually(lambda: flood.sent > 0, timeout=WAIT)
        await never_awaited(flood.is_done, window=HELD_BACK)
        assert process.stdout is not None
        output = await asyncio.wait_for(process.stdout.read(), WAIT)
        status = await asyncio.wait_for(process.wait(), WAIT)

    assert output == FLOOD * FLOODS
    assert status == 3


async def test_stderr_the_caller_doesnt_read_holds_the_runner_back(tmp_path: Path) -> None:
    socket_path = tmp_path / "r.sock"

    async with (
        flooding(socket_path, StderrFrame) as flood,
        RunnerClient(socket_path).spawn("own", ["yes"], "/", {}) as process,
    ):
        await eventually(lambda: flood.sent > 0, timeout=WAIT)
        await never_awaited(flood.is_done, window=HELD_BACK)
        assert process.stderr is not None
        errors = await asyncio.wait_for(process.stderr.read(), WAIT)
        status = await asyncio.wait_for(process.wait(), WAIT)

    assert errors == FLOOD * FLOODS
    assert status == 3


async def test_communicate_reads_held_back_stderr_whole(tmp_path: Path) -> None:
    socket_path = tmp_path / "r.sock"

    async with (
        flooding(socket_path, StderrFrame),
        RunnerClient(socket_path).spawn("own", ["yes"], "/", {}, CHUNK) as process,
    ):
        output = await asyncio.wait_for(process.communicate(), WAIT)

    assert output == (b"", FLOOD * FLOODS)
    assert process.returncode == 3


async def test_communicate_reads_held_back_output_whole(tmp_path: Path) -> None:
    socket_path = tmp_path / "r.sock"

    async with (
        flooding(socket_path),
        RunnerClient(socket_path).spawn("own", ["yes"], "/", {}, CHUNK) as process,
    ):
        output = await asyncio.wait_for(process.communicate(), WAIT)

    assert output == (FLOOD * FLOODS, b"")
    assert process.returncode == 3


async def test_leaving_the_block_while_output_is_held_back_ends_promptly(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "r.sock"

    async with flooding(socket_path) as flood:
        async with asyncio.timeout(END_WAIT / 2):
            async with RunnerClient(socket_path).spawn("own", ["yes"], "/", {}) as process:
                await eventually(lambda: flood.sent > 0, timeout=WAIT)
                await never_awaited(flood.is_done, window=HELD_BACK)

    assert process.returncode is None


async def test_leaving_the_block_right_after_reading_held_back_output_ends_promptly(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "r.sock"

    async with flooding(socket_path):
        async with asyncio.timeout(END_WAIT / 2):
            async with RunnerClient(socket_path).spawn("own", ["yes"], "/", {}, 1) as process:
                assert process.stdout is not None
                first = await process.stdout.readexactly(len(FLOOD))

    assert first == FLOOD


LONG_LINE = b"x" * 2048 + b"\n"
"""A line twice as long as the small limit the tests give the client."""


async def test_a_line_longer_than_the_clients_limit_fails_to_read(tmp_path: Path) -> None:
    socket_path = tmp_path / "r.sock"
    answer = encode_frame(StdoutFrame(frame="stdout", data=LONG_LINE)) + encode_frame(
        ExitedFrame(frame="exited", status=0)
    )

    async with (
        answering(socket_path, answer),
        RunnerClient(socket_path).spawn("own", ["cat"], "/", {}, 1024) as process,
    ):
        assert process.stdout is not None
        with pytest.raises(ValueError, match="limit"):
            await asyncio.wait_for(process.stdout.readline(), WAIT)


async def test_a_line_within_the_default_limit_reads_whole(tmp_path: Path) -> None:
    socket_path = tmp_path / "r.sock"
    answer = encode_frame(StdoutFrame(frame="stdout", data=LONG_LINE)) + encode_frame(
        ExitedFrame(frame="exited", status=0)
    )

    async with (
        answering(socket_path, answer),
        RunnerClient(socket_path).spawn("own", ["cat"], "/", {}) as process,
    ):
        assert process.stdout is not None
        line = await asyncio.wait_for(process.stdout.readline(), WAIT)

    assert line == LONG_LINE


async def test_a_line_longer_than_the_default_limit_reads_whole_within_the_spawns_limit(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "r.sock"
    longer = b"x" * (ASYNCIO_STREAM_LIMIT * 2) + b"\n"
    pieces = [longer[start : start + CHUNK] for start in range(0, len(longer), CHUNK)]
    answer = b"".join(
        encode_frame(StdoutFrame(frame="stdout", data=piece)) for piece in pieces
    ) + encode_frame(ExitedFrame(frame="exited", status=0))

    async with (
        answering(socket_path, answer),
        RunnerClient(socket_path).spawn(
            "own", ["cat"], "/", {}, ASYNCIO_STREAM_LIMIT * 4
        ) as process,
    ):
        assert process.stdout is not None
        line = await asyncio.wait_for(process.stdout.readline(), WAIT)

    assert line == longer


class Dropping(asyncio.WriteTransport):
    """A transport dropping whatever is written to it, for a process whose stdin no one
    reads."""

    def __init__(self) -> None:
        super().__init__()
        self._closing = False

    def write(self, data: bytes | bytearray | memoryview[int]) -> None:
        """Drop ``data``."""

    def write_eof(self) -> None:
        """Do nothing."""

    def is_closing(self) -> bool:
        """Whether it was closed."""
        return self._closing

    def close(self) -> None:
        """Mark it closed."""
        self._closing = True


class Counting(asyncio.StreamReader):
    """A stream of frames counting the lines read from it."""

    def __init__(self) -> None:
        super().__init__(MAX_LINE)
        self.taken = 0

    async def readline(self) -> bytes:
        """The next line, counted."""
        self.taken += 1
        return await super().readline()

    async def is_past(self, count: int) -> bool:
        """Whether more than ``count`` lines were read."""
        return self.taken > count


@pytest.mark.parametrize(
    ("limit", "taken"),
    [(1024, 1), (ASYNCIO_STREAM_LIMIT, 3)],
    ids=["small limit", "default limit"],
)
async def test_reading_frames_pauses_once_twice_the_limit_waits_unread(
    limit: int, taken: int
) -> None:
    frames = Counting()
    for _ in range(FLOODS):
        frames.feed_data(encode_frame(StdoutFrame(frame="stdout", data=FLOOD)))
    frames.feed_data(encode_frame(ExitedFrame(frame="exited", status=0)))
    frames.feed_eof()
    reader = asyncio.StreamReader()
    writer = asyncio.StreamWriter(
        Dropping(), asyncio.StreamReaderProtocol(reader), reader, asyncio.get_running_loop()
    )
    process = RunnerProcess(frames, writer, Path("r.sock"), limit)

    await eventually(lambda: frames.taken >= taken, timeout=WAIT)
    await never_awaited(lambda: frames.is_past(taken), window=0.2)
    await process.end()
    writer.close()


def test_both_kinds_of_process_are_running_processes() -> None:
    kinds: list[type[RunningProcess]] = [asyncio.subprocess.Process, RunnerProcess]

    assert len(kinds) == 2


def make_build_root(tmp_path: Path) -> Path:
    """A root holding the build context ``repo`` with a Dockerfile."""
    root = tmp_path / "root"
    (root / "repo").mkdir(parents=True)
    (root / "repo" / "Dockerfile").write_text("FROM debian\n")
    return root


async def test_build_returns_the_image_id_handing_on_each_line_of_output(tmp_path: Path) -> None:
    root = make_build_root(tmp_path)
    answer = {"iid": "abc123", "stdout": "STEP 1/2\nSTEP 2/2\n", "stderr": "warn"}
    runner, scenario = make_runner(tmp_path, {"build": answer}, (root,))
    socket_path = tmp_path / "r.sock"
    lines: list[str] = []
    spec = BuildSpec(str(root / "repo"), "Dockerfile", "toolchain", {"orbit.test": "x"})

    async with served(socket_path, runner):
        image_id = await RunnerClient(socket_path).build(spec, lines.append)

    assert image_id == "abc123"
    assert [line for line in lines if line.startswith("STEP")] == ["STEP 1/2", "STEP 2/2"]
    assert "warn" in lines
    [build] = [a for a in calls(scenario) if a[0] == "build"]
    assert build[3:5] == ["--target", "toolchain"]
    assert "orbit.test=x" in build


async def test_a_build_runs_on_its_run_network_with_the_proxy_and_mirror_build_args(
    tmp_path: Path,
) -> None:
    root = make_build_root(tmp_path)
    runner, scenario = make_runner(tmp_path, {"build": {"iid": "abc123"}}, (root,))
    socket_path = tmp_path / "r.sock"
    build_args = {
        "HTTPS_PROXY": "http://orbit-gateway-testrunner:3128",
        "NO_PROXY": "orbit-gateway-testrunner,localhost,127.0.0.1,::1",
        "PIP_INDEX_URL": "https://pypi.example.com/simple",
    }
    spec = replace(
        BuildSpec(str(root / "repo"), "Dockerfile", None, {}),
        network=RunNetwork("w1"),
        build_args=build_args,
    )

    async with served(socket_path, runner):
        await RunnerClient(socket_path).build(spec, print)

    [build] = [a for a in calls(scenario) if a[0] == "build"]
    assert build[build.index("--network") + 1] == f"orbit-run-{RUNNER_ID}-w1"
    assert [build[i + 1] for i, a in enumerate(build) if a == "--build-arg"] == [
        f"{name}={value}" for name, value in build_args.items()
    ]


async def test_a_build_arg_that_isnt_a_variable_name_is_refused(tmp_path: Path) -> None:
    root = make_build_root(tmp_path)
    runner, scenario = make_runner(tmp_path, {}, (root,))
    socket_path = tmp_path / "r.sock"
    spec = replace(
        BuildSpec(str(root / "repo"), "Dockerfile", None, {}), build_args={"--network": "host"}
    )

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="build argument name '--network'"):
            await RunnerClient(socket_path).build(spec, print)
    assert [a for a in calls(scenario) if a[0] == "build"] == []


async def test_a_build_the_runner_refuses_fails_with_its_reason(tmp_path: Path) -> None:
    root = make_build_root(tmp_path)
    runner, _ = make_runner(tmp_path, {}, (root,))
    socket_path = tmp_path / "r.sock"
    spec = BuildSpec(str(root / "repo"), "../Dockerfile", None, {})

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="The runner refused: the Dockerfile"):
            await RunnerClient(socket_path).build(spec, print)


async def test_a_failing_build_fails_with_podmans_last_lines(tmp_path: Path) -> None:
    root = make_build_root(tmp_path)
    answer = {"stderr": "Error: building at STEP 2\n", "exit": 1}
    runner, _ = make_runner(tmp_path, {"build": answer}, (root,))
    socket_path = tmp_path / "r.sock"
    spec = BuildSpec(str(root / "repo"), "Dockerfile", None, {})

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match=r"couldn't carry out .* building at STEP 2"):
            await RunnerClient(socket_path).build(spec, print)


async def test_add_slice_returns_the_slices_image_id(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"build": {"iid": "slice1"}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        image_id = await RunnerClient(socket_path).add_slice(
            "habitat1", "localhost/tools", {"orbit.test": "x"}, print
        )

    assert image_id == "slice1"
    [inspect] = [a for a in calls(scenario) if a[:2] == ["image", "inspect"]]
    assert inspect[-1] == "habitat1"
    [build] = recorded_builds(scenario)
    assert build["dockerfile"] == build_slice_dockerfile("habitat1", "localhost/tools", "")
    assert "orbit.test=x" in build["argv"]


def build_frames(*chunks: bytes | StdoutFrame | StderrFrame) -> bytes:
    """The frames carrying ``chunks``, a bare chunk on stdout, then a ``built`` frame."""
    return b"".join(
        [
            *(
                encode_frame(StdoutFrame(data=chunk) if isinstance(chunk, bytes) else chunk)
                for chunk in chunks
            ),
            encode_frame(BuiltFrame(image_id="i")),
        ]
    )


@pytest.mark.parametrize(
    ("chunks", "expected"),
    [
        ((b"one\nt", b"wo\n\nsix"), ["one", "two", "", "six"]),
        ((b"abcdefghij\n",), ["abcd", "efgh", "ij"]),
        ((b"abcd", b"efgh"), ["abcd", "efgh"]),
        ((b"\xff\n",), ["\ufffd"]),
        (
            (StdoutFrame(data=b"ab"), StderrFrame(data=b"cd\n"), StdoutFrame(data=b"ef\n")),
            ["cd", "abef"],
        ),
    ],
    ids=[
        "split across frames",
        "longer than the limit",
        "exactly the limit",
        "not utf-8",
        "streams interleaved mid-line",
    ],
)
async def test_build_output_is_cut_into_lines_of_at_most_the_limit(
    tmp_path: Path, chunks: tuple[bytes | StdoutFrame | StderrFrame, ...], expected: list[str]
) -> None:
    socket_path = tmp_path / "r.sock"
    lines: list[str] = []
    spec = BuildSpec("/c", "Dockerfile", None, {})

    async with answering(socket_path, build_frames(*chunks)):
        image_id = await RunnerClient(socket_path, limit=4).build(spec, lines.append)

    assert (image_id, lines) == ("i", expected)


@pytest.mark.parametrize(
    ("answer", "named"),
    [
        (b"", "before the build ended"),
        (b'{"frame": "done"}\n', "unexpected done frame"),
    ],
    ids=["nothing", "wrong frame"],
)
async def test_a_build_ending_without_its_image_id_fails(
    tmp_path: Path, answer: bytes, named: str
) -> None:
    socket_path = tmp_path / "r.sock"

    async with answering(socket_path, answer):
        with pytest.raises(RuntimeFailed, match=named):
            await RunnerClient(socket_path).add_slice("h", "t", {}, print)


OWN_POD = {"Id": "pod1", "Labels": {RUNNER_LABEL: RUNNER_ID}}
"""A pod ``pod ps`` lists carrying the runner's label."""


async def test_start_pod_returns_the_pod_and_carries_each_spec_into_it(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "work").mkdir(parents=True)
    runner, scenario = make_runner(
        tmp_path, {"pod create": {"stdout": "pod1\n"}, "run": {"stdout": "c1\n"}}, (root,)
    )
    socket_path = tmp_path / "r.sock"
    spec = replace(
        SPEC,
        binds=(BindMount(str(root / "work"), "/work", "writable"),),
        env={"A": "1"},
        memory=convert_megabytes(512),
        labels={"orbit.side": "provider"},
        home_files={".x": "y"},
    )
    real_sources = {str(root / "work"): str((root / "work").resolve())}

    async with served(socket_path, runner):
        started = await RunnerClient(socket_path).start_pod([spec], {"orbit.pair": "p1"})

    assert started == StartedPod("pod1", ("c1",))
    assert list(build_pod_create_arguments("image", {"orbit.pair": "p1"}, RUNNER_ID, 0)) in calls(
        scenario
    )
    assert list(build_pod_run_arguments(spec, "pod1", RUNNER_ID, real_sources)) in calls(scenario)
    assert list(build_home_file_arguments("c1", ".x")) in calls(scenario)


async def test_a_start_pod_the_runner_refuses_fails_as_refused(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="a pod's network is none"):
            await RunnerClient(socket_path).start_pod([replace(SPEC, network=RunNetwork("w1"))], {})


@pytest.mark.parametrize(
    ("kind", "refusal"), [("turn", "only a check's container"), ("check", "no test Podman")]
)
async def test_a_spec_asking_for_the_test_podman_carries_its_kind_to_the_runner(
    tmp_path: Path, kind: ContainerKind, refusal: str
) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}})
    socket_path = tmp_path / "r.sock"
    spec = replace(SPEC, kind=kind, test_access="test-podman")

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match=refusal):
            await RunnerClient(socket_path).start(spec)

    assert [arguments for arguments in calls(scenario) if arguments[0] == "run"] == []


async def test_stop_pod_removes_the_pod(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"pod ps": listing(OWN_POD)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).stop_pod("pod1")

    assert calls(scenario)[-1] == ["pod", "rm", "--force", "pod1"]


async def test_stopping_another_runners_pod_fails_as_refused(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="refused"):
            await RunnerClient(socket_path).stop_pod("theirs")
