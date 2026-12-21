"""The runner's server over a real Unix socket, its ``PodmanRunner`` running the stand-in
``podman`` of ``tests/fake_podman.py``."""

import asyncio
import base64
import json
import os
import signal
import stat
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import StartedContainer
from orbit.agent.domain.containers import RUNNER_LABEL, ContainerSpec
from orbit.agent.domain.registries_conf import RegistryPlan, render_registry_plan
from orbit.agent.domain.runner_networks import GatewaySettings
from orbit.agent.domain.runner_rules import build_slice_dockerfile
from orbit.agent.external.podman_runner import PodmanRunner, RunnerSettings
from orbit.agent.external.runner_server import (
    DROP_IN_MODE,
    REMOTE_REGISTRIES,
    STOPPING,
    LocalRegistries,
    SocketInUse,
    SocketPathTaken,
    serve_runner,
)
from orbit.agent.external.runner_wire import CHUNK, MAX_LINE
from orbit.execution.cancelling import stop
from tests.registry_keys import find_drop_in_keys
from tests.runner_sockets import WAIT, ask, encode, find_no_capacity, read_frames, served
from tests.waiting import eventually

FAKE_PODMAN = Path(__file__).parent / "fake_podman.py"

RUNNER_ID = "testrunner"

OWN = {"Id": "own", "Image": "debian", "Labels": {RUNNER_LABEL: RUNNER_ID}, "State": "running"}
"""A container ``ps`` lists carrying the runner's label."""

START = {"request": "start", "image": "debian", "user": "root", "network": "none"}
"""A ``start`` request the runner accepts."""


def make_runner(
    tmp_path: Path, scenario: Mapping[str, Any], roots: tuple[Path, ...] = ()
) -> tuple[PodmanRunner, Path]:
    """A runner whose Podman is the stand-in answering ``scenario``, binding from ``roots``,
    and the scenario's path."""
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps({"ps": listing(), **scenario}))
    podman = (sys.executable, str(FAKE_PODMAN), str(scenario_path))
    return PodmanRunner(podman, RUNNER_ID, [str(root) for root in roots]), scenario_path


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


def listing(*containers: Mapping[str, Any]) -> dict[str, Any]:
    """The answer of a ``ps`` listing ``containers``."""
    return {"stdout": json.dumps(list(containers))}


def chunk(data: bytes) -> str:
    """``data`` as the wire carries it."""
    return base64.b64encode(data).decode()


async def test_a_valid_start_is_answered_with_the_containers_id(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode(START))

    assert frames == [{"frame": "started", "container_id": "abc123", "address": None}]


@pytest.mark.parametrize(
    ("extra", "named"),
    [
        ({"privileged": True}, "privileged"),
        ({"cap_add": ["SYS_ADMIN"]}, "cap_add"),
        ({"devices": ["/dev/kvm"]}, "devices"),
        ({"network": "host"}, "network"),
        ({"network": "orbit-egress-testrunner"}, "network"),
        ({"network": {"name": "orbit-run-w1"}}, "network"),
        ({"uidmap": ["0:0:65536"]}, "uidmap"),
        ({"gidmap": ["0:0:65536"]}, "gidmap"),
        ({"userns": "host"}, "userns"),
        ({"identity": "root"}, "identity"),
    ],
)
async def test_a_start_asking_for_more_than_the_wire_allows_is_refused_without_podman(
    tmp_path: Path, extra: dict[str, Any], named: str
) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        before = calls(scenario)
        [frame] = await ask(socket_path, encode({**START, **extra}))

    assert frame["frame"] == "refused"
    assert named in frame["reason"]
    assert calls(scenario) == before


async def test_a_start_on_a_run_network_joins_that_network(tmp_path: Path) -> None:
    answers = {"run": {"stdout": "abc123\n"}, "inspect": {"stdout": "10.213.1.2\n"}}
    runner, scenario = make_runner(tmp_path, answers)
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode({**START, "network": {"workspace_id": "w1"}}))

    assert frames == [{"frame": "started", "container_id": "abc123", "address": "10.213.1.2"}]
    [run] = [argv for argv in calls(scenario) if argv[0] == "run"]
    assert run[run.index("--network") : run.index("--network") + 2] == [
        "--network",
        "orbit-run-testrunner-w1",
    ]


async def test_a_start_on_a_run_network_no_workspace_names_is_refused(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        before = calls(scenario)
        [frame] = await ask(socket_path, encode({**START, "network": {"workspace_id": "../w"}}))

    assert frame["frame"] == "refused"
    assert "run network's workspace id" in frame["reason"]
    assert calls(scenario) == before


GATEWAY = {
    "request": "gateway",
    "upstream_host": "orbit",
    "upstream_port": 18779,
    "workspace_id": "w1",
    "allowed": ["api.anthropic.com"],
    "report_token": "token",
}
"""A ``gateway`` request a runner with a gateway image accepts."""


async def test_a_gateway_is_answered_with_the_url_runs_reach_it_at(tmp_path: Path) -> None:
    _, scenario = make_runner(tmp_path, {"network ls": {"stdout": "[]"}})
    podman = (sys.executable, str(FAKE_PODMAN), str(scenario))
    runner = PodmanRunner(
        podman, RUNNER_ID, [], RunnerSettings(gateway=GatewaySettings("localhost/orbit"))
    )
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode(GATEWAY))

    assert frames == [{"frame": "gateway", "url": "http://orbit-gateway-testrunner:8080/mcp"}]
    assert [argv[0] for argv in calls(scenario)][-2:] == ["run", "exec"]


async def test_a_gateway_without_a_gateway_image_is_refused(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        before = calls(scenario)
        [frame] = await ask(socket_path, encode(GATEWAY))

    assert frame["frame"] == "refused"
    assert "--gateway-image" in frame["reason"]
    assert calls(scenario) == before


async def test_a_gateway_allowing_what_isnt_a_host_name_is_refused(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        before = calls(scenario)
        [frame] = await ask(socket_path, encode({**GATEWAY, "allowed": ["https://evil/"]}))

    assert frame == {"frame": "refused", "reason": "allowed: 'https://evil/' isn't a host name"}
    assert calls(scenario) == before


async def test_a_gateway_naming_a_mirror_that_isnt_a_host_name_is_refused(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        [frame] = await ask(socket_path, encode({**GATEWAY, "mirrors": ["https://evil/"]}))

    assert frame == {"frame": "refused", "reason": "allowed: 'https://evil/' isn't a host name"}


@pytest.mark.parametrize("port", [0, 65536, "18779"])
async def test_a_gateway_with_a_port_the_wire_doesnt_allow_is_refused(
    tmp_path: Path, port: object
) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        [frame] = await ask(socket_path, encode({**GATEWAY, "upstream_port": port}))

    assert frame["frame"] == "refused"
    assert "upstream_port" in frame["reason"]


async def test_a_bind_outside_the_roots_is_refused_without_podman(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, (root,))
    socket_path = tmp_path / "r.sock"
    bind = {"source": str(tmp_path), "target": "/work", "mode": "writable"}

    async with served(socket_path, runner):
        before = calls(scenario)
        [frame] = await ask(socket_path, encode({**START, "binds": [bind]}))

    assert frame["frame"] == "refused"
    assert "outside the runner's roots" in frame["reason"]
    assert str(tmp_path) in frame["reason"]
    assert calls(scenario) == before


@pytest.mark.parametrize(
    ("line", "named"),
    [
        (encode({"request": "build"}), "build"),
        (b"not json\n", "JSON"),
        (b"[]\n", "object"),
    ],
)
async def test_a_line_that_isnt_a_request_is_refused(
    tmp_path: Path, line: bytes, named: str
) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        [frame] = await ask(socket_path, line)

    assert frame["frame"] == "refused"
    assert named in frame["reason"]


async def test_a_line_longer_than_the_limit_is_refused(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        [frame] = await ask(socket_path, b"x" * (MAX_LINE + 1) + b"\n")

    assert frame == {"frame": "refused", "reason": f"the line is longer than {MAX_LINE} bytes"}


async def test_a_connection_closed_before_its_request_gets_nothing(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        reader, writer = await asyncio.open_unix_connection(str(socket_path))
        writer.write_eof()
        assert await read_frames(reader) == []
        writer.close()
        assert (await ask(socket_path, encode({"request": "list"})))[0]["frame"] == "containers"


async def test_podman_failing_is_answered_with_its_message(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"run": {"stderr": "Error: no such image\n", "exit": 125}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode(START))

    assert frames == [
        {"frame": "failed", "message": "podman run exited with 125: Error: no such image"}
    ]


class BrokenRunner(PodmanRunner):
    """A runner whose ``start`` fails as nothing expects."""

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        raise RuntimeError("broken")


async def test_an_unexpected_error_fails_only_its_own_connection(tmp_path: Path) -> None:
    _, scenario = make_runner(tmp_path, {})
    podman = (sys.executable, str(FAKE_PODMAN), str(scenario))
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, BrokenRunner(podman, RUNNER_ID, ())):
        failed = await ask(socket_path, encode(START))
        listed = await ask(socket_path, encode({"request": "list"}))

    assert failed == [{"frame": "failed", "message": "the runner failed: broken"}]
    assert listed == [{"frame": "containers", "containers": []}]


async def test_list_answers_the_runners_containers_from_ps(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode({"request": "list", "labels": {}}))

    assert frames == [
        {
            "frame": "containers",
            "containers": [
                {"id": "own", "image": "debian", "labels": OWN["Labels"], "state": "running"}
            ],
        }
    ]


async def test_processes_answers_the_containers_processes_by_pid(tmp_path: Path) -> None:
    stats = (
        "9 (sleep) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 900 1000 200\n"
        "1 (catatonit) S 0 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 500 1000 200\n"
    )
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"stdout": stats}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode({"request": "processes", "container_id": "own"}))

    assert frames == [
        {
            "frame": "processes",
            "processes": [{"pid": 1, "start_ticks": 500}, {"pid": 9, "start_ticks": 900}],
        }
    ]


async def test_processes_of_another_runners_container_is_refused(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        request = encode({"request": "processes", "container_id": "other"})
        [frame] = await ask(socket_path, request)

    assert frame["frame"] == "refused"
    assert "'other'" in frame["reason"]


async def test_prune_removes_the_containers_ps_lists(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        before = len(calls(scenario))
        frames = await ask(socket_path, encode({"request": "prune", "labels": {}}))

    assert frames == [{"frame": "done"}]
    assert calls(scenario)[before:][-1] == ["rm", "--force", "own"]


async def test_stop_removes_the_runners_container(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode({"request": "stop", "container_id": "own"}))

    assert frames == [{"frame": "done"}]
    assert calls(scenario)[-1] == ["rm", "--force", "own"]


async def test_stopping_another_runners_container_is_refused(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        [frame] = await ask(socket_path, encode({"request": "stop", "container_id": "other"}))

    assert frame["frame"] == "refused"
    assert "'other'" in frame["reason"]


EXEC = {"request": "exec", "container_id": "own", "command": ["cat"], "cwd": "/", "env": {}}
"""An ``exec`` request the runner accepts."""


async def test_exec_relays_stdin_to_stdout_frames_and_ends_with_the_status(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"exit": 3}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        reader, writer = await asyncio.open_unix_connection(str(socket_path))
        writer.write(encode(EXEC))
        writer.write(encode({"frame": "stdin", "data": chunk(b"hi")}))
        writer.write(encode({"frame": "close_stdin"}))
        writer.write(encode({"frame": "stdin", "data": chunk(b"late")}))
        frames = await read_frames(reader)
        writer.close()

    output = b"".join(base64.b64decode(f["data"]) for f in frames if f["frame"] == "stdout")
    assert output == b"hi"
    assert frames[-1] == {"frame": "exited", "status": 3}


async def test_exec_relays_stderr_as_its_own_frames(tmp_path: Path) -> None:
    local = {"local": True}
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN), "exec": local})
    socket_path = tmp_path / "r.sock"
    command = ["sh", "-c", "echo oops >&2"]

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode({**EXEC, "command": command}))

    assert {"frame": "stderr", "data": chunk(b"oops\n")} in frames
    assert frames[-1] == {"frame": "exited", "status": 0}


async def test_exec_output_goes_out_in_frames_of_at_most_a_chunk(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"local": True}})
    socket_path = tmp_path / "r.sock"
    size = 300_000
    command = ["head", "-c", str(size), "/dev/zero"]

    async with served(socket_path, runner):
        reader, writer = await asyncio.open_unix_connection(str(socket_path))
        writer.write(encode({**EXEC, "command": command}))
        lines = (await asyncio.wait_for(reader.read(), WAIT)).splitlines(keepends=True)
        writer.close()

    frames = [json.loads(line) for line in lines]
    pieces = [base64.b64decode(f["data"]) for f in frames if f["frame"] == "stdout"]
    assert b"".join(pieces) == bytes(size)
    assert len(pieces) > 1
    assert all(len(piece) <= CHUNK for piece in pieces)
    assert all(len(line) <= MAX_LINE for line in lines)
    assert len(encode({"frame": "stdout", "data": chunk(bytes(CHUNK))})) <= MAX_LINE
    assert frames[-1] == {"frame": "exited", "status": 0}


async def test_an_exec_the_rules_refuse_is_refused_without_running(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        before = calls(scenario)
        [frame] = await ask(socket_path, encode({**EXEC, "cwd": "work"}))

    assert frame["frame"] == "refused"
    assert "'work'" in frame["reason"]
    assert calls(scenario) == before


def is_kill(arguments: list[str]) -> bool:
    """Whether ``arguments`` deliver SIGKILL to a command in the container."""
    return arguments[:2] == ["exec", "own"] and str(signal.SIGKILL.value) in arguments


async def test_closing_the_connection_mid_exec_kills_the_command(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"hang": True}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        _, writer = await asyncio.open_unix_connection(str(socket_path))
        writer.write(encode(EXEC))
        await eventually(lambda: any(a[:2] == ["exec", "--interactive"] for a in calls(scenario)))
        writer.close()
        await eventually(lambda: any(map(is_kill, calls(scenario))), timeout=WAIT)


async def test_a_signal_frame_is_delivered_to_the_command(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"hang": True}})
    socket_path = tmp_path / "r.sock"
    term = str(signal.SIGTERM.value)

    def is_delivered() -> bool:
        return any(a[:2] == ["exec", "own"] and a[5:6] == [term] for a in calls(scenario))

    async with served(socket_path, runner):
        _, writer = await asyncio.open_unix_connection(str(socket_path))
        writer.write(encode(EXEC))
        await eventually(lambda: any(a[:2] == ["exec", "--interactive"] for a in calls(scenario)))
        writer.write(encode({"frame": "signal", "number": signal.SIGTERM.value}))
        await eventually(is_delivered, timeout=WAIT)
        writer.close()


@pytest.mark.parametrize(
    ("line", "named"),
    [
        (encode({"frame": "stdin", "data": "!!"}), "data"),
        (encode({"frame": "signal", "number": 0}), "number"),
        (encode({"frame": "signal", "number": signal.SIGSTOP.value}), "isn't one the runner"),
        (encode({"frame": "signal", "number": signal.SIGALRM.value}), "isn't one the runner"),
        (b"y" * (MAX_LINE + 1) + b"\n", "longer than"),
    ],
    ids=["bad base64", "bad signal", "stop signal", "unforwarded signal", "too long"],
)
async def test_a_refused_frame_mid_exec_is_answered_and_kills_the_command(
    tmp_path: Path, line: bytes, named: str
) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"hang": True}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        reader, writer = await asyncio.open_unix_connection(str(socket_path))
        writer.write(encode(EXEC))
        writer.write(line)
        frames = await read_frames(reader)
        writer.close()

    assert frames[-1]["frame"] == "refused"
    assert named in frames[-1]["reason"]
    assert all(frame["frame"] != "exited" for frame in frames)
    assert any(map(is_kill, calls(scenario)))


async def test_stopping_the_runner_mid_exec_answers_the_connection(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN), "exec": {"hang": True}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner) as serving:
        reader, writer = await asyncio.open_unix_connection(str(socket_path))
        writer.write(encode(EXEC))
        await eventually(lambda: any(a[:2] == ["exec", "--interactive"] for a in calls(scenario)))
        await stop(serving)
        frames = await read_frames(reader)
        writer.close()

    assert frames == [{"frame": "failed", "message": STOPPING}]


async def test_the_socket_is_private_and_removed_once_the_runner_stops(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        assert stat.S_IMODE(socket_path.stat().st_mode) == 0o600

    assert not socket_path.exists()


async def test_a_stale_socket_at_the_path_is_replaced(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"
    async with served(socket_path, runner):
        os.link(socket_path, tmp_path / "stale.sock")
    (tmp_path / "stale.sock").rename(socket_path)

    async with served(socket_path, runner):
        assert (await ask(socket_path, encode({"request": "list"})))[0]["frame"] == "containers"


async def test_a_socket_another_runner_listens_on_makes_the_runner_refuse_to_start(
    tmp_path: Path,
) -> None:
    first, _ = make_runner(tmp_path, {})
    (tmp_path / "second").mkdir()
    second, second_scenario = make_runner(tmp_path / "second", {"ps": listing(OWN)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, first):
        with pytest.raises(SocketInUse, match="another runner is listening"):
            await serve_runner(socket_path, second, lambda _: None)

        assert (await ask(socket_path, encode({"request": "list"})))[0]["frame"] == "containers"
    assert calls(second_scenario) == []


async def test_a_regular_file_at_the_path_makes_the_runner_refuse_to_start(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"
    socket_path.write_text("mine")

    with pytest.raises(SocketPathTaken):
        await serve_runner(socket_path, runner, lambda _: None)

    assert socket_path.read_text() == "mine"
    assert calls(scenario) == []


async def test_a_socket_that_cant_be_bound_fails_to_start(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})

    with pytest.raises(FileNotFoundError):
        await serve_runner(tmp_path / "missing" / "r.sock", runner, lambda _: None)


async def test_leftovers_are_removed_before_the_first_request_is_served(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"ps": listing(OWN)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        assert calls(scenario) == [
            ["pod", "ps", "--format", "json", "--filter", f"label={RUNNER_LABEL}={RUNNER_ID}"],
            ["ps", "--all", "--format", "json", "--filter", f"label={RUNNER_LABEL}={RUNNER_ID}"],
            ["rm", "--force", "own"],
        ]


def make_build_root(tmp_path: Path) -> Path:
    """A root holding the build context ``repo`` with a Dockerfile, a symlink ``escape`` to a
    directory outside it, and that directory."""
    root = tmp_path / "root"
    (root / "repo").mkdir(parents=True)
    (root / "repo" / "Dockerfile").write_text("FROM debian\n")
    (tmp_path / "outside").mkdir()
    (root / "escape").symlink_to(tmp_path / "outside")
    return root


def build_request(root: Path, **fields: Any) -> dict[str, Any]:
    """A ``build`` of ``root``'s context, with ``fields`` beside or in place of its own."""
    return {"request": "build", "context": str(root / "repo"), "dockerfile": "Dockerfile", **fields}


async def test_a_build_streams_podmans_output_and_ends_with_the_image_id(tmp_path: Path) -> None:
    root = make_build_root(tmp_path)
    answer = {"iid": "abc123", "stdout": "STEP 1/2\nSTEP 2/2\n"}
    runner, scenario = make_runner(tmp_path, {"build": answer}, (root,))
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode(build_request(root, labels={"orbit.test": "x"})))

    output = b"".join(base64.b64decode(f["data"]) for f in frames if f["frame"] == "stdout")
    assert (output, frames[-1]) == (
        b"STEP 1/2\nSTEP 2/2\n",
        {"frame": "built", "image_id": "abc123"},
    )
    [build] = [argv for argv in calls(scenario) if argv[0] == "build"]
    assert build[-1] == str((root / "repo").resolve())
    assert "orbit.test=x" in build


@pytest.mark.parametrize(
    ("fields", "named"),
    [
        ({"network": "host"}, "network"),
        ({"network": "orbit-egress-testrunner"}, "network"),
        ({"network": {"name": "orbit-run-w1"}}, "network"),
        ({"privileged": True}, "privileged"),
        ({"context": "/elsewhere"}, "outside the runner's roots"),
        ({"dockerfile": "../Dockerfile"}, "'../Dockerfile'"),
        ({"target": "-x"}, "'-x'"),
        ({"labels": {RUNNER_LABEL: "other"}}, "the runner's own"),
    ],
)
async def test_a_build_the_runner_refuses_is_refused_without_podman(
    tmp_path: Path, fields: dict[str, Any], named: str
) -> None:
    root = make_build_root(tmp_path)
    runner, scenario = make_runner(tmp_path, {"build": {"iid": "abc"}}, (root,))
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        before = calls(scenario)
        [frame] = await ask(socket_path, encode(build_request(root, **fields)))

    assert frame["frame"] == "refused"
    assert named in frame["reason"]
    assert calls(scenario) == before


async def test_a_build_of_a_symlinked_context_leaving_the_roots_is_refused(tmp_path: Path) -> None:
    root = make_build_root(tmp_path)
    runner, scenario = make_runner(tmp_path, {"build": {"iid": "abc"}}, (root,))
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        before = calls(scenario)
        [frame] = await ask(socket_path, encode(build_request(root, context=str(root / "escape"))))

    assert frame["frame"] == "refused"
    assert str(tmp_path / "outside") in frame["reason"]
    assert calls(scenario) == before


async def test_a_failing_build_is_answered_with_podmans_stderr_after_its_output(
    tmp_path: Path,
) -> None:
    root = make_build_root(tmp_path)
    answer = {"stderr": "Error: no such image\n", "exit": 125}
    runner, _ = make_runner(tmp_path, {"build": answer}, (root,))
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode(build_request(root)))

    assert frames == [
        {"frame": "stderr", "data": chunk(b"Error: no such image\n")},
        {"frame": "failed", "message": "podman build exited with 125: Error: no such image"},
    ]


async def test_add_slice_streams_the_slices_build_and_ends_with_its_image_id(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"build": {"iid": "slice1", "stderr": "warn\n"}})
    socket_path = tmp_path / "r.sock"
    request = {
        "request": "add_slice",
        "habitat_image": "habitat1",
        "tools_image": "localhost/tools",
    }

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode(request))

    assert frames == [
        {"frame": "stderr", "data": chunk(b"warn\n")},
        {"frame": "built", "image_id": "slice1"},
    ]
    [*_, inspect, _] = calls(scenario)
    assert inspect[:2] == ["image", "inspect"]
    assert inspect[-1] == "habitat1"
    [build] = recorded_builds(scenario)
    assert build["dockerfile"] == build_slice_dockerfile("habitat1", "localhost/tools", "")


POD_SPEC = {"image": "debian", "user": "root", "network": "none"}
"""A spec of a ``start_pod`` request the runner accepts."""

OWN_POD = {"Id": "pod1", "Labels": {RUNNER_LABEL: RUNNER_ID}}
"""A pod ``pod ps`` lists carrying the runner's label."""


async def test_a_valid_start_pod_is_answered_with_the_pod_and_its_containers(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(
        tmp_path, {"pod create": {"stdout": "pod1\n"}, "run": {"stdout": "c1\n"}}
    )
    socket_path = tmp_path / "r.sock"
    request = {"request": "start_pod", "specs": [POD_SPEC, POD_SPEC], "labels": {"pair": "p1"}}

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode(request))

    assert frames == [{"frame": "started_pod", "pod_id": "pod1", "container_ids": ["c1", "c1"]}]
    assert [arguments[:4] for arguments in calls(scenario)[-3:]] == [
        ["pod", "create", "--network", "none"],
        ["run", "--detach", "--init", "--label"],
        ["run", "--detach", "--init", "--label"],
    ]


@pytest.mark.parametrize(
    ("specs", "named"),
    [
        ([{**POD_SPEC, "privileged": True}], "specs.0.privileged"),
        ([{**POD_SPEC, "uidmap": ["0:0:65536"]}], "uidmap"),
        ([POD_SPEC, {**POD_SPEC, "network": "open"}], "specs.1.network"),
        ([POD_SPEC, {**POD_SPEC, "network": {"workspace_id": "w1"}}], "a pod's network is none"),
        ([], "the pod holds no containers"),
        ([POD_SPEC] * 5, "more than 4"),
    ],
)
async def test_a_start_pod_the_runner_refuses_is_refused_without_podman(
    tmp_path: Path, specs: list[dict[str, Any]], named: str
) -> None:
    runner, scenario = make_runner(tmp_path, {"pod create": {"stdout": "pod1\n"}})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        before = calls(scenario)
        [frame] = await ask(socket_path, encode({"request": "start_pod", "specs": specs}))

    assert frame["frame"] == "refused"
    assert named in frame["reason"]
    assert calls(scenario) == before


async def test_stop_pod_removes_the_runners_pod(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"pod ps": listing(OWN_POD)})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode({"request": "stop_pod", "pod_id": "pod1"}))

    assert frames == [{"frame": "done"}]
    assert calls(scenario)[-1] == ["pod", "rm", "--force", "pod1"]


async def test_stopping_another_runners_pod_is_refused(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        [frame] = await ask(socket_path, encode({"request": "stop_pod", "pod_id": "theirs"}))

    assert frame["frame"] == "refused"
    assert "'theirs'" in frame["reason"]


CONFIGURE = {
    "request": "configure_registries",
    "mirrors": {"docker.io": ["mirror.example.com/docker", "m2:5000"]},
    "blocked": ["quay.io"],
}
"""A ``configure_registries`` request."""

DROP_IN_TEXT = render_registry_plan(
    RegistryPlan({"docker.io": ("mirror.example.com/docker", "m2:5000")}, ("quay.io",))
)
"""The drop-in the runner renders for :data:`CONFIGURE`."""


async def test_configure_registries_writes_the_drop_in_whole_and_answers_done(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {})
    socket_path, drop_in = tmp_path / "r.sock", tmp_path / "conf.d" / "90-orbit.conf"

    async with served(socket_path, runner, find_no_capacity, LocalRegistries(drop_in)):
        before = calls(scenario)
        frames = await ask(socket_path, encode(CONFIGURE))

    assert frames == [{"frame": "done"}]
    assert drop_in.read_text() == DROP_IN_TEXT
    assert stat.S_IMODE(drop_in.stat().st_mode) == DROP_IN_MODE
    assert [path.name for path in drop_in.parent.iterdir()] == [drop_in.name]
    assert calls(scenario) == before


async def test_configure_registries_replaces_the_drop_in_there(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path, drop_in = tmp_path / "r.sock", tmp_path / "90-orbit.conf"
    drop_in.write_text("# stale\n")

    async with served(socket_path, runner, find_no_capacity, LocalRegistries(drop_in)):
        await ask(socket_path, encode(CONFIGURE))

    assert drop_in.read_text() == DROP_IN_TEXT


async def test_a_runner_reaching_a_remote_podman_refuses_configure_registries(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path = tmp_path / "r.sock"

    async with served(socket_path, runner):
        frames = await ask(socket_path, encode(CONFIGURE))

    assert frames == [{"frame": "refused", "reason": REMOTE_REGISTRIES}]
    assert REMOTE_REGISTRIES == (
        "This runner reaches a remote Podman and can't change its registries."
    )


async def test_a_drop_in_that_cant_be_written_fails_naming_its_path(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path, blocker = tmp_path / "r.sock", tmp_path / "file"
    blocker.write_text("not a directory")
    drop_in = blocker / "90-orbit.conf"

    async with served(socket_path, runner, find_no_capacity, LocalRegistries(drop_in)):
        [frame] = await ask(socket_path, encode(CONFIGURE))

    assert frame["frame"] == "failed"
    assert frame["message"].startswith(f"Can't write {drop_in}: ")


@pytest.mark.parametrize(
    "name",
    [
        "https://m.example.com",
        "m.example.com insecure",
        "m.example.com\ninsecure = true",
        'm.example.com"',
        "m.example.com]",
    ],
)
@pytest.mark.parametrize(
    "where",
    [
        lambda name: {"mirrors": {name: ["m.example.com"]}},
        lambda name: {"mirrors": {"docker.io": ["m.example.com", name]}},
        lambda name: {"blocked": ["quay.io", name]},
    ],
)
async def test_configure_registries_naming_what_isnt_a_registry_is_refused_writing_nothing(
    tmp_path: Path, name: str, where: Callable[[str], dict[str, object]]
) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path, drop_in = tmp_path / "r.sock", tmp_path / "90-orbit.conf"

    async with served(socket_path, runner, find_no_capacity, LocalRegistries(drop_in)):
        [frame] = await ask(socket_path, encode({"request": "configure_registries", **where(name)}))

    assert frame["frame"] == "refused"
    assert repr(name) in frame["reason"]
    assert not drop_in.exists()


async def test_configure_registries_carrying_drop_in_text_is_refused_writing_nothing(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path, drop_in = tmp_path / "r.sock", tmp_path / "90-orbit.conf"
    request = {"request": "configure_registries", "text": "[[registry]]\ninsecure = true\n"}

    async with served(socket_path, runner, find_no_capacity, LocalRegistries(drop_in)):
        [frame] = await ask(socket_path, encode(request))

    assert frame["frame"] == "refused"
    assert not drop_in.exists()


async def test_the_drop_in_the_runner_writes_holds_only_locations_mirrors_and_blocked(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, {})
    socket_path, drop_in = tmp_path / "r.sock", tmp_path / "90-orbit.conf"

    async with served(socket_path, runner, find_no_capacity, LocalRegistries(drop_in)):
        await ask(socket_path, encode(CONFIGURE))

    assert find_drop_in_keys(drop_in.read_text()) == {
        "registry",
        "registry.location",
        "registry.mirror",
        "registry.mirror.location",
        "registry.blocked",
    }


def test_by_default_the_runner_writes_podmans_own_drop_in() -> None:
    assert LocalRegistries().path == Path("/etc/containers/registries.conf.d/90-orbit.conf")
