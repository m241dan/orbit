import asyncio
import json
import signal
import socket
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import replace
from ipaddress import IPv4Network
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.container_processes import make_container_scanner
from orbit.agent.application.ports import (
    MAX_STREAM_BUFFER_BYTES,
    ContainerInfo,
    ProcessReading,
    RunningProcess,
    RuntimeFailed,
    StartedPod,
)
from orbit.agent.domain.cgroup_memory import ProcessEnding
from orbit.agent.domain.containers import (
    RUNNER_LABEL,
    BindMount,
    BuildSpec,
    ContainerKind,
    ContainerSpec,
    RunNetwork,
)
from orbit.agent.domain.egress import EgressList, GatewayAllowances, NetworkEgress
from orbit.agent.domain.habitat_settings import (
    ImageSettings,
    NetworkMode,
)
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.registries_conf import (
    build_registry_plan,
    render_registry_plan,
)
from orbit.agent.domain.runner_networks import GatewaySettings, GatewayTarget
from orbit.agent.domain.runner_rules import (
    ContainerStart,
    PodMemberStart,
    PodStart,
    StartPlace,
    build_home_file_arguments,
    build_memory_events_arguments,
    build_slice_dockerfile,
    build_start_arguments,
)
from orbit.agent.domain.stray_processes import ProcessIdentity, find_strays
from orbit.agent.external.gateway_wire import parse_allowances
from orbit.agent.external.podman_runner import PodmanRunner, RunnerSettings
from orbit.agent.external.runner_client import END_WAIT, RunnerClient, RunnerProcess
from orbit.agent.external.runner_server import STOPPING, LocalRegistries
from orbit.agent.external.runner_wire import (
    CHUNK,
    MAX_LINE_BYTES,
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
from tests.podman_calls import fake_podman_command, read_builds, read_calls, write_scenario
from tests.runner_sockets import WAIT, find_no_capacity, served
from tests.spawner_fakes import HereProcess
from tests.waiting import eventually, never_awaited

RUNNER_ID = "testrunner"

OWN = {"Id": "own", "Image": "debian", "Labels": {RUNNER_LABEL: RUNNER_ID}, "State": "running"}

SPEC = ContainerSpec(
    image="debian",
    user="root",
    binds=(),
    env={},
    network="none",
    memory=None,
    labels={},
)


def make_runner(
    tmp_path: Path, scenario: Mapping[str, Any], roots: tuple[Path, ...] = (), owner_id: int = 0
) -> tuple[PodmanRunner, Path]:
    scenario_path = write_scenario(tmp_path, {"ps": listing(OWN), **scenario})
    return PodmanRunner(
        fake_podman_command(scenario_path),
        RUNNER_ID,
        [str(root) for root in roots],
        RunnerSettings(owner_id),
    ), scenario_path


def listing(*containers: Mapping[str, Any]) -> dict[str, Any]:
    return {"stdout": json.dumps(list(containers))}


def is_started(scenario_path: Path) -> bool:
    return any(a[:2] == ["exec", "--interactive"] for a in read_calls(scenario_path))


def is_kill(arguments: list[str]) -> bool:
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

    [run] = [argv for argv in read_calls(scenario) if argv[0] == "run"]
    assert "orbit-run-testrunner-w1" in run


async def test_gateway_returns_the_url_runs_reach_orbit_at(tmp_path: Path) -> None:
    _, scenario = make_runner(tmp_path, {"network ls": {"stdout": "[]"}, "ps": listing()})
    podman = fake_podman_command(scenario)
    runner = PodmanRunner(
        podman, RUNNER_ID, [], RunnerSettings(gateway=GatewaySettings("localhost/orbit"))
    )
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        url = await RunnerClient(socket_path).ensure_gateway(GatewayTarget("orbit", 18779, "w1"))

    assert url == "http://orbit-gateway-testrunner:8080/mcp"
    [run] = [argv for argv in read_calls(scenario) if argv[0] == "run"]
    assert run[run.index("--upstream") + 1] == "http://orbit:18779/mcp"


async def test_gateway_hands_the_runner_the_list_and_token_it_writes_into_the_gateway(
    tmp_path: Path,
) -> None:
    _, scenario = make_runner(tmp_path, {"network ls": {"stdout": "[]"}, "ps": listing()})
    podman = fake_podman_command(scenario)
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


async def test_remove_network_removes_the_workspaces_run_network(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing()})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).remove_network("w1")

    assert read_calls(scenario)[-1] == ["network", "rm", "orbit-run-testrunner-w1"]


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


async def test_start_carries_every_field_of_the_spec(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    runner, scenario = make_runner(
        tmp_path, {"run": {"stdout": "abc123\n"}}, (root,), owner_id=1001
    )
    socket_path = tmp_path / "r.sock"
    spec = ContainerSpec(
        image="debian",
        user="root",
        binds=(BindMount(str(root), "/work", "read-only"),),
        env={"A": "b"},
        network="none",
        memory=convert_megabytes(512),
        labels={"kind": "turn"},
        identity="mapped",
        home_files={".claude/settings.json": "{}"},
    )
    place = StartPlace(RUNNER_ID, 1001)

    async with served(socket_path, runner):
        await RunnerClient(socket_path).start(spec)

    start = ContainerStart(spec, {str(root): str(root.resolve())})
    assert list(build_start_arguments(start, place)) in read_calls(scenario)
    written = json.loads(Path(f"{scenario}.stdin").read_text().splitlines()[-1])
    assert written["argv"] == list(build_home_file_arguments("abc123", ".claude/settings.json"))
    assert written["stdin"] == "{}"


TMP_SPEC = replace(
    SPEC, kind="check", memory=convert_megabytes(4096), tmp_size=convert_megabytes(512)
)


async def test_start_carries_a_checks_in_memory_tmp_to_podman(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).start(TMP_SPEC)

    start = build_start_arguments(ContainerStart(TMP_SPEC, {}), StartPlace(RUNNER_ID, 0))
    assert "--tmpfs" in start
    assert list(start) in read_calls(scenario)


async def test_start_pod_carries_a_members_in_memory_tmp_to_podman(tmp_path: Path) -> None:
    runner, scenario = make_runner(
        tmp_path, {"pod create": {"stdout": "pod1\n"}, "run": {"stdout": "c1\n"}}
    )
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).start_pod([TMP_SPEC], {"orbit.pair": "p1"})

    member = build_start_arguments(PodMemberStart(TMP_SPEC, {}, "pod1"), StartPlace(RUNNER_ID, 0))
    assert "--tmpfs" in member
    assert list(member) in read_calls(scenario)


async def test_start_leaves_out_the_limit_and_maps_a_spec_doesnt_ask_for(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, owner_id=1001)
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).start(SPEC)

    start = build_start_arguments(ContainerStart(SPEC, {}), StartPlace(RUNNER_ID, 1001))
    assert list(start) in read_calls(scenario)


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
    assert any(a[0] == "ps" and "label=kind=turn" in a for a in read_calls(scenario))


async def test_prune_removes_the_containers_carrying_the_labels(tmp_path: Path) -> None:
    turn = {**OWN, "Id": "turn", "Labels": {RUNNER_LABEL: RUNNER_ID, "kind": "turn"}}
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN, turn)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).prune({"kind": "turn"})

    assert any(a[0] == "ps" and "label=kind=turn" in a for a in read_calls(scenario))
    assert [a for a in read_calls(scenario) if a[0] == "rm"][-1] == [
        "rm",
        "--force",
        "--volumes",
        "turn",
    ]


async def test_stop_removes_the_container(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).stop("own")

    assert ["rm", "--force", "--volumes", "own"] in read_calls(scenario)


async def test_stopping_another_runners_container_fails_as_refused(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="refused"):
            await RunnerClient(socket_path).stop("theirs")


async def test_processes_returns_the_containers_processes(tmp_path: Path) -> None:
    stats = "9\n9 (sleep) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 900 1000 200\nsleep 300\n"
    runner, _ = make_runner(tmp_path, {"exec": {"stdout": stats}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        processes = await RunnerClient(socket_path).list_processes("own")

    assert [
        (process.pid, process.start_ticks, process.command, process.parent_pid)
        for process in processes
    ] == [(9, 900, "sleep 300", 1)]


def stat_record(pid: int, name: str, parent: int, start_ticks: int, command: str) -> str:
    fields_before_start = " ".join(["0"] * 17)
    return (
        f"{pid}\n{pid} ({name}) S {parent} {fields_before_start} {start_ticks} 0 0 0\n{command}\n"
    )


async def test_a_scan_through_the_runner_leaves_out_the_forwarders_forked_child(
    tmp_path: Path,
) -> None:
    forwarder = ProcessIdentity(pid=20, start_ticks=3)
    baseline = frozenset({ProcessIdentity(pid=1, start_ticks=1), forwarder})
    stats = (
        stat_record(1, "catatonit", 0, 1, "catatonit")
        + stat_record(20, "busybox", 1, 3, "busybox tcpsvd")
        + stat_record(21, "busybox", 20, 4, "busybox nc")
        + stat_record(30, "sleep", 1, 5, "sleep 300")
    )
    runner, _ = make_runner(tmp_path, {"exec": {"stdout": stats}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        scan = make_container_scanner(RunnerClient(socket_path))("own")
        now = await scan()

    strays = find_strays(baseline, now, frozenset({forwarder}))
    assert isinstance(strays, frozenset)
    assert {stray.pid for stray in strays} == {30}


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


@pytest.mark.parametrize(("after", "ending"), [(1, "killed_for_memory"), (0, "exited")])
async def test_a_spawned_process_ends_as_its_exited_frame_says(
    tmp_path: Path, after: int, ending: ProcessEnding
) -> None:
    exec_answers = [
        {"stdout": "oom_kill 0\n"},
        {"exit": 137},
        {"stdout": f"oom_kill {after}\n"},
    ]
    runner, _ = make_runner(tmp_path, {"exec": exec_answers})
    socket_path = tmp_path / "r.sock"

    async with (
        served(socket_path, runner),
        RunnerClient(socket_path).spawn(
            "own", ["cat"], "/", {}, ProcessReading(memory_watch="watched")
        ) as process,
    ):
        running = process.ending
        assert process.stdin is not None
        process.stdin.close()
        status = await asyncio.wait_for(process.wait(), WAIT)

    assert (running, status, process.ending) == ("exited", 137, ending)


async def test_an_unwatched_spawn_reads_no_memory_events_and_ends_exited(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"exec": {"exit": 137}})
    socket_path = tmp_path / "r.sock"

    async with (
        served(socket_path, runner),
        RunnerClient(socket_path).spawn("own", ["cat"], "/", {}) as process,
    ):
        assert process.stdin is not None
        process.stdin.close()
        status = await asyncio.wait_for(process.wait(), WAIT)

    assert (status, process.ending) == (137, "exited")
    assert list(build_memory_events_arguments("own")) not in read_calls(scenario)


async def test_spawn_runs_the_command_in_its_cwd_with_its_env(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"exec": {}})
    socket_path = tmp_path / "r.sock"

    async with (
        served(socket_path, runner),
        RunnerClient(socket_path).spawn("own", ["cat"], "/work", {"NAME": "value"}) as process,
    ):
        await asyncio.wait_for(process.communicate(), WAIT)

    [run] = [a for a in read_calls(scenario) if a[:2] == ["exec", "--interactive"]]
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
        killed = any(map(is_kill, read_calls(scenario)))

    assert killed
    assert process.returncode is None


async def test_a_signal_sent_reaches_the_command(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"exec": {"hang": True}})
    socket_path = tmp_path / "r.sock"
    term = str(signal.SIGTERM.value)

    def is_delivered() -> bool:
        return any(a[:2] == ["exec", "own"] and a[5:6] == [term] for a in read_calls(scenario))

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


async def test_a_watched_spawn_of_another_runners_container_fails_as_it_opens(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        with pytest.raises(RuntimeFailed, match="refused"):
            async with RunnerClient(socket_path).spawn(
                "theirs", ["cat"], "/", {}, ProcessReading(memory_watch="watched")
            ):
                pass


async def test_a_watched_spawn_the_runner_drops_before_answering_fails_as_it_opens(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "r.sock"

    async with answering(socket_path, b"x" * (MAX_LINE_BYTES + 1) + b"\n"):
        with pytest.raises(RuntimeFailed, match="Lost the runner"):
            async with RunnerClient(socket_path).spawn(
                "own", ["cat"], "/", {}, ProcessReading(memory_watch="watched")
            ):
                pass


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
    """Reads each request's first line, sends ``answer`` and closes the connection."""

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
        (b"x" * (MAX_LINE_BYTES + 1) + b"\n", "Lost the runner"),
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
    """Records the frames an ``exec`` session sends until its stdin closes, then exits with status
    0."""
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

    server = await asyncio.start_unix_server(handle, str(socket_path), limit=MAX_LINE_BYTES)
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

FLOODS = 64
"""Far more frames than the client's bound and the socket's buffers hold together."""

HELD_BACK = 0.2
"""How long, in seconds, a flood is watched to see it held back: several times what sending it all
takes when the caller reads."""


class Flooding:
    def __init__(self) -> None:
        self.sent = 0

    async def is_done(self) -> bool:
        return self.sent == FLOODS


@asynccontextmanager
async def flooding(
    socket_path: Path, kind: type[StdoutFrame | StderrFrame] = StdoutFrame
) -> AsyncIterator[Flooding]:
    """Drains after each frame, then exits with status 3; it aborts the connection, as a killed
    command's session ends, once the client ends its side."""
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
        RunnerClient(socket_path).spawn("own", ["yes"], "/", {}, ProcessReading(CHUNK)) as process,
    ):
        output = await asyncio.wait_for(process.communicate(), WAIT)

    assert output == (b"", FLOOD * FLOODS)
    assert process.returncode == 3


async def test_communicate_reads_held_back_output_whole(tmp_path: Path) -> None:
    socket_path = tmp_path / "r.sock"

    async with (
        flooding(socket_path),
        RunnerClient(socket_path).spawn("own", ["yes"], "/", {}, ProcessReading(CHUNK)) as process,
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
            async with RunnerClient(socket_path).spawn(
                "own", ["yes"], "/", {}, ProcessReading(1)
            ) as process:
                assert process.stdout is not None
                first = await process.stdout.readexactly(len(FLOOD))

    assert first == FLOOD


LONG_LINE = b"x" * 2048 + b"\n"


async def test_a_line_longer_than_the_clients_limit_fails_to_read(tmp_path: Path) -> None:
    socket_path = tmp_path / "r.sock"
    answer = encode_frame(StdoutFrame(frame="stdout", data=LONG_LINE)) + encode_frame(
        ExitedFrame(frame="exited", status=0)
    )

    async with (
        answering(socket_path, answer),
        RunnerClient(socket_path).spawn("own", ["cat"], "/", {}, ProcessReading(1024)) as process,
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
    longer = b"x" * (MAX_STREAM_BUFFER_BYTES * 2) + b"\n"
    pieces = [longer[start : start + CHUNK] for start in range(0, len(longer), CHUNK)]
    answer = b"".join(
        encode_frame(StdoutFrame(frame="stdout", data=piece)) for piece in pieces
    ) + encode_frame(ExitedFrame(frame="exited", status=0))

    async with (
        answering(socket_path, answer),
        RunnerClient(socket_path).spawn(
            "own", ["cat"], "/", {}, ProcessReading(MAX_STREAM_BUFFER_BYTES * 4)
        ) as process,
    ):
        assert process.stdout is not None
        line = await asyncio.wait_for(process.stdout.readline(), WAIT)

    assert line == longer


class Dropping(asyncio.WriteTransport):
    def __init__(self) -> None:
        super().__init__()
        self._closing = False

    def write(self, data: bytes | bytearray | memoryview[int]) -> None: ...

    def write_eof(self) -> None: ...

    def is_closing(self) -> bool:
        return self._closing

    def close(self) -> None:
        self._closing = True


class Counting(asyncio.StreamReader):
    def __init__(self) -> None:
        super().__init__(MAX_LINE_BYTES)
        self.taken = 0

    async def readline(self) -> bytes:
        self.taken += 1
        return await super().readline()

    async def is_past(self, count: int) -> bool:
        return self.taken > count


@pytest.mark.parametrize(
    ("limit", "taken"),
    [(1024, 1), (MAX_STREAM_BUFFER_BYTES, 3)],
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
    await never_awaited(lambda: frames.is_past(taken), window=0.02, poll=0)
    await process.end()
    writer.close()


def test_both_kinds_of_process_are_running_processes() -> None:
    kinds: list[type[RunningProcess]] = [HereProcess, RunnerProcess]

    assert len(kinds) == 2


def make_build_root(tmp_path: Path) -> Path:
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
    [build] = [a for a in read_calls(scenario) if a[0] == "build"]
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

    [build] = [a for a in read_calls(scenario) if a[0] == "build"]
    assert build[build.index("--network") + 1] == f"orbit-run-{RUNNER_ID}-w1"
    assert [build[i + 1] for i, a in enumerate(build) if a == "--build-arg"] == [
        f"{name}={value}" for name, value in build_args.items()
    ]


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
    [inspect] = [a for a in read_calls(scenario) if a[:2] == ["image", "inspect"]]
    assert inspect[-1] == "habitat1"
    [build] = read_builds(scenario)
    assert build["dockerfile"] == build_slice_dockerfile("habitat1", "localhost/tools", "")
    assert "orbit.test=x" in build["argv"]


def build_frames(*chunks: bytes | StdoutFrame | StderrFrame) -> bytes:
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
    assert list(
        build_start_arguments(
            PodStart({"orbit.pair": "p1"}, SPEC.identity), StartPlace(RUNNER_ID, 0)
        )
    ) in read_calls(scenario)
    assert list(
        build_start_arguments(PodMemberStart(spec, real_sources, "pod1"), StartPlace(RUNNER_ID, 0))
    ) in read_calls(scenario)
    assert list(build_home_file_arguments("c1", ".x")) in read_calls(scenario)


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

    assert [arguments for arguments in read_calls(scenario) if arguments[0] == "run"] == []


async def test_stop_pod_removes_the_pod(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"pod ps": listing(OWN_POD)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        await RunnerClient(socket_path).stop_pod("pod1")

    assert read_calls(scenario)[-1] == ["pod", "rm", "--force", "pod1"]
