"""``orbit runner``: its options checked, its Podman built, and where it listens said."""

import os
import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from ipaddress import IPv4Network
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.runner_networks import DEFAULT_RUN_SUBNETS, GatewaySettings
from orbit.agent.domain.runner_rules import PodmanForTests
from orbit.agent.external.meminfo import read_memory_capacity
from orbit.agent.external.podman_runner import PodmanFailed, PodmanRunner, RunnerSettings
from orbit.agent.external.runner_server import LocalRegistries, Registries, RemoteRegistries
from orbit.cli import app

runner = CliRunner()


@dataclass
class Runner:
    """What ``orbit runner`` built: each Podman runner's arguments, and the sockets served."""

    built: list[tuple[tuple[str, ...], str, list[str]]] = field(default_factory=list)
    owner_ids: list[int] = field(default_factory=list)
    gateways: list[GatewaySettings] = field(default_factory=list)
    sockets: list[Path] = field(default_factory=list)
    capacities: list[Callable[[], Memory | None]] = field(default_factory=list)
    test_podmans: list[PodmanForTests | None] = field(default_factory=list)
    auth_files: list[str | None] = field(default_factory=list)
    registries: list[Registries] = field(default_factory=list)

    def build(
        self,
        podman: Sequence[str],
        runner_id: str,
        roots: Sequence[str],
        settings: RunnerSettings = RunnerSettings(),  # noqa: B008 - frozen, so shared safely.
    ) -> PodmanRunner:
        self.built.append((tuple(podman), runner_id, list(roots)))
        self.owner_ids.append(settings.owner_id)
        self.gateways.append(settings.gateway)
        self.test_podmans.append(settings.test_podman)
        self.auth_files.append(settings.auth_file)
        return PodmanRunner(podman, runner_id, roots, settings)

    async def serve_runner(
        self,
        socket_path: Path,
        podman_runner: PodmanRunner,
        announce: Callable[[str], None],
        find_capacity: Callable[[], Memory | None],
        registries: Registries,
    ) -> None:
        self.sockets.append(socket_path)
        self.capacities.append(find_capacity)
        self.registries.append(registries)
        announce(str(socket_path))


@pytest.fixture
def recording(monkeypatch: pytest.MonkeyPatch) -> Runner:
    fake = Runner()
    monkeypatch.setattr("orbit.cli.runner.PodmanRunner", fake.build)
    monkeypatch.setattr("orbit.cli.runner.serve_runner", fake.serve_runner)
    return fake


ROOT_OPTIONS = ["--checkouts", "--homes", "--mirrors", "--workspaces", "--contracts"]


@pytest.mark.parametrize("option", ROOT_OPTIONS)
def test_a_root_option_given_a_symlinked_directory_passes_its_real_path(
    option: str, tmp_path: Path, recording: Runner
) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")

    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), option, str(tmp_path / "link")]
    )

    assert result.exit_code == 0, result.output
    assert recording.built == [(("podman",), "local", [os.path.realpath(tmp_path / "real")])]


@pytest.mark.parametrize("option", ROOT_OPTIONS)
def test_a_root_option_given_a_non_directory_exits_2_naming_it(
    option: str, tmp_path: Path, recording: Runner
) -> None:
    not_directory = tmp_path / "file"
    not_directory.write_text("not a directory")

    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), option, str(not_directory)]
    )

    assert result.exit_code == 2
    assert f"{option} {not_directory} isn't a directory." in result.output
    assert recording.sockets == []


def test_a_missing_checkouts_directory_exits_2_naming_it(tmp_path: Path, recording: Runner) -> None:
    missing = tmp_path / "missing"

    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--checkouts", str(missing)]
    )

    assert result.exit_code == 2
    assert f"--checkouts {missing} isn't a directory." in result.output
    assert recording.sockets == []


def test_the_runner_defaults_to_local_podman_with_no_roots(
    tmp_path: Path, recording: Runner
) -> None:
    socket_path = tmp_path / "r.sock"

    result = runner.invoke(app, ["runner", "--socket", str(socket_path)])

    assert result.exit_code == 0, result.output
    assert recording.built == [(("podman",), "local", [])]
    assert recording.owner_ids == [0]
    assert recording.gateways == [GatewaySettings(None, DEFAULT_RUN_SUBNETS)]
    assert recording.test_podmans == [None]
    assert recording.auth_files == [None]
    assert recording.registries == [LocalRegistries()]
    assert recording.sockets == [socket_path]
    assert result.output == f"orbit runner listening on {socket_path}\n"


def test_the_runner_resolves_its_roots_and_passes_the_podman_url(
    tmp_path: Path, recording: Runner
) -> None:
    (tmp_path / "homes").mkdir()
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")

    result = runner.invoke(
        app,
        [
            "runner",
            "--socket",
            str(tmp_path / "r.sock"),
            "--homes",
            str(tmp_path / "homes"),
            "--contracts",
            str(tmp_path / "link"),
            "--id",
            "ci",
            "--podman",
            "podman-remote",
            "--podman-url",
            "unix:///run/podman.sock",
        ],
    )

    assert result.exit_code == 0, result.output
    assert recording.built == [
        (
            ("podman-remote", "--url", "unix:///run/podman.sock"),
            "ci",
            [os.path.realpath(tmp_path / "homes"), os.path.realpath(tmp_path / "real")],
        )
    ]


def test_a_runner_reaching_a_remote_podman_leaves_its_registries_alone(
    tmp_path: Path, recording: Runner
) -> None:
    result = runner.invoke(
        app,
        ["runner", "--socket", str(tmp_path / "r.sock"), "--podman-url", "unix:///p.sock"],
    )

    assert result.exit_code == 0, result.output
    assert recording.registries == [RemoteRegistries()]


def test_an_auth_file_holding_logins_is_the_one_podman_reads(
    tmp_path: Path, recording: Runner
) -> None:
    auth = tmp_path / "auth.json"
    auth.write_text('{"auths": {}}')
    auth.chmod(0o600)

    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--auth-file", str(auth)]
    )

    assert result.exit_code == 0, result.output
    assert recording.auth_files == [os.path.realpath(auth)]


def test_an_auth_file_linked_from_a_shared_directory_is_read_at_its_target(
    tmp_path: Path, recording: Runner
) -> None:
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    target = private / "auth.json"
    target.write_text('{"auths": {}}')
    target.chmod(0o600)
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o770)
    link = shared / "auth.json"
    link.symlink_to(target)

    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--auth-file", str(link)]
    )

    assert result.exit_code == 0, result.output
    assert recording.auth_files == [os.path.realpath(target)]


def test_an_auth_file_linked_into_a_directory_others_can_write_stops_the_runner(
    tmp_path: Path, recording: Runner
) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    target = shared / "auth.json"
    target.write_text('{"auths": {}}')
    target.chmod(0o600)
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    link = private / "auth.json"
    link.symlink_to(target)

    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--auth-file", str(link)]
    )

    assert result.exit_code == 2
    assert str(link) in result.output
    assert f"{os.path.realpath(shared)}, mode 0777" in result.output
    assert recording.sockets == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root stats through a mode-000 directory")
def test_an_auth_file_the_runner_cannot_stat_stops_the_runner(
    tmp_path: Path, recording: Runner
) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    auth = locked / "auth.json"
    auth.write_text('{"auths": {}}')
    auth.chmod(0o600)
    locked.chmod(0o000)
    try:
        result = runner.invoke(
            app, ["runner", "--socket", str(tmp_path / "r.sock"), "--auth-file", str(auth)]
        )
    finally:
        locked.chmod(0o700)

    assert result.exit_code == 2
    assert str(auth) in result.output
    assert "Permission denied" in result.output
    assert recording.sockets == []


@pytest.mark.parametrize("mode", [0o644, 0o640])
def test_an_auth_file_others_can_read_stops_the_runner_by_path_and_mode(
    mode: int, tmp_path: Path, recording: Runner
) -> None:
    auth = tmp_path / "auth.json"
    auth.write_text('{"auths": {}}')
    auth.chmod(mode)

    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--auth-file", str(auth)]
    )

    assert result.exit_code == 2
    assert str(auth) in result.output
    assert f"mode {mode:04o}" in result.output
    assert recording.sockets == []


def test_an_auth_file_in_a_directory_others_can_write_stops_the_runner(
    tmp_path: Path, recording: Runner
) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    auth = shared / "auth.json"
    auth.write_text('{"auths": {}}')
    auth.chmod(0o600)

    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--auth-file", str(auth)]
    )

    assert result.exit_code == 2
    assert f"{shared}, mode 0777" in result.output
    assert recording.sockets == []


def test_an_auth_file_under_a_directory_others_can_write_stops_the_runner(
    tmp_path: Path, recording: Runner
) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    private = shared / "private"
    private.mkdir(mode=0o700)
    auth = private / "auth.json"
    auth.write_text('{"auths": {}}')
    auth.chmod(0o600)

    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--auth-file", str(auth)]
    )

    assert result.exit_code == 2
    assert str(auth) in result.output
    assert f"{os.path.realpath(shared)}, mode 0777" in result.output
    assert recording.sockets == []


@pytest.mark.parametrize("made", ["empty", "missing", "directory", "dev-null"])
def test_an_auth_file_that_holds_nothing_names_none(
    made: str, tmp_path: Path, recording: Runner
) -> None:
    auth = Path(os.devnull) if made == "dev-null" else tmp_path / "auth.json"
    if made == "empty":
        auth.write_text("")
        auth.chmod(0o666)
    if made == "directory":
        auth.mkdir()

    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--auth-file", str(auth)]
    )

    assert result.exit_code == 0, result.output
    assert recording.auth_files == [None]


def test_the_owner_id_option_reaches_the_podman_runner(tmp_path: Path, recording: Runner) -> None:
    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--owner-id", "1001"]
    )

    assert result.exit_code == 0, result.output
    assert recording.owner_ids == [1001]


def test_the_gateway_image_and_run_subnets_reach_the_podman_runner(
    tmp_path: Path, recording: Runner
) -> None:
    result = runner.invoke(
        app,
        [
            "runner",
            "--socket",
            str(tmp_path / "r.sock"),
            "--gateway-image",
            "localhost/orbit:latest",
            "--run-subnets",
            "10.77.0.0/20",
        ],
    )

    assert result.exit_code == 0, result.output
    assert recording.gateways == [
        GatewaySettings("localhost/orbit:latest", IPv4Network("10.77.0.0/20"))
    ]


def test_the_memory_option_is_the_capacity_the_runner_answers(
    tmp_path: Path, recording: Runner
) -> None:
    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--memory-mb", "6000"]
    )

    assert result.exit_code == 0, result.output
    [find_capacity] = recording.capacities
    assert find_capacity() == convert_megabytes(6000)


def test_without_the_memory_option_the_runner_reads_its_capacity(
    tmp_path: Path, recording: Runner
) -> None:
    result = runner.invoke(app, ["runner", "--socket", str(tmp_path / "r.sock")])

    assert result.exit_code == 0, result.output
    assert recording.capacities == [read_memory_capacity]


@pytest.mark.parametrize("memory_mb", ["0", "-1", "lots"])
def test_a_memory_option_that_isnt_a_positive_number_exits_2(
    memory_mb: str, tmp_path: Path, recording: Runner
) -> None:
    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--memory-mb", memory_mb]
    )

    assert result.exit_code == 2
    assert recording.sockets == []


@pytest.mark.parametrize("pool", ["10.77.0.0/24", "fd00::/48", "10.77.0.1/16", "lots"])
def test_run_subnets_that_arent_an_ipv4_pool_of_two_slash_24s_exit_2(
    pool: str, tmp_path: Path, recording: Runner
) -> None:
    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--run-subnets", pool]
    )

    assert result.exit_code == 2
    assert "--run-subnets takes an IPv4 CIDR such as 10.213.0.0/16" in result.output
    assert recording.sockets == []


@pytest.mark.parametrize("runner_id", ["a-b", "-a", "a/b", ""])
def test_a_runner_id_with_a_dash_or_that_names_no_network_exits_2(
    runner_id: str, tmp_path: Path, recording: Runner
) -> None:
    result = runner.invoke(app, ["runner", "--socket", str(tmp_path / "r.sock"), "--id", runner_id])

    assert result.exit_code == 2
    assert f"--id {runner_id!r} isn't letters, digits, '_' and '.'" in result.output
    assert recording.sockets == []


@pytest.mark.parametrize("owner_id", ["-1", "root"])
def test_an_owner_id_that_isnt_a_non_negative_number_exits_2(
    owner_id: str, tmp_path: Path, recording: Runner
) -> None:
    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), "--owner-id", owner_id]
    )

    assert result.exit_code == 2
    assert recording.sockets == []


def test_a_regular_file_at_the_socket_path_exits_2(tmp_path: Path) -> None:
    socket_path = tmp_path / "r.sock"
    socket_path.write_text("mine")

    result = runner.invoke(app, ["runner", "--socket", str(socket_path)])

    assert result.exit_code == 2
    assert f"Can't listen on {socket_path}: it exists and isn't a socket" in result.output


def test_a_socket_another_runner_listens_on_exits_2(tmp_path: Path) -> None:
    socket_path = tmp_path / "r.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listening:
        listening.bind(str(socket_path))
        listening.listen()

        result = runner.invoke(app, ["runner", "--socket", str(socket_path)])

    assert result.exit_code == 2
    assert f"Can't listen on {socket_path}: another runner is listening on it" in result.output
    assert socket_path.is_socket()


def test_podman_failing_to_remove_the_leftovers_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*_: object) -> None:
        raise PodmanFailed("podman ps exited with 125: no service")

    monkeypatch.setattr("orbit.cli.runner.serve_runner", fail)

    result = runner.invoke(app, ["runner", "--socket", str(tmp_path / "r.sock")])

    assert result.exit_code == 2
    assert (
        "Can't remove the runner's leftover containers: podman ps exited with 125: no service"
        in result.output
    )


def test_ctrl_c_stops_the_runner_quietly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def interrupt(*_: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("orbit.cli.runner.serve_runner", interrupt)

    result = runner.invoke(app, ["runner", "--socket", str(tmp_path / "r.sock")])

    assert result.exit_code == 0


def test_the_test_socket_and_scratch_give_the_runner_a_test_podman_at_their_real_paths(
    tmp_path: Path, recording: Runner
) -> None:
    (tmp_path / "real-sock").mkdir()
    (tmp_path / "sock").symlink_to(tmp_path / "real-sock")
    (tmp_path / "scratch").mkdir()

    result = runner.invoke(
        app,
        [
            "runner",
            "--socket",
            str(tmp_path / "r.sock"),
            "--test-socket",
            str(tmp_path / "sock" / "podman.sock"),
            "--test-scratch",
            str(tmp_path / "scratch"),
        ],
    )

    assert result.exit_code == 0, result.output
    assert recording.test_podmans == [
        PodmanForTests(
            os.path.join(os.path.realpath(tmp_path / "real-sock"), "podman.sock"),
            os.path.realpath(tmp_path / "scratch"),
        )
    ]


@pytest.mark.parametrize("option", ["--test-socket", "--test-scratch"])
def test_a_test_socket_or_scratch_alone_exits_2_asking_for_both(
    option: str, tmp_path: Path, recording: Runner
) -> None:
    result = runner.invoke(
        app, ["runner", "--socket", str(tmp_path / "r.sock"), option, str(tmp_path)]
    )

    assert result.exit_code == 2
    assert "--test-socket and --test-scratch go together: give both or neither." in result.output
    assert recording.sockets == []


def test_a_test_socket_in_a_missing_directory_exits_2_naming_it(
    tmp_path: Path, recording: Runner
) -> None:
    missing = tmp_path / "missing"

    result = runner.invoke(
        app,
        [
            "runner",
            "--socket",
            str(tmp_path / "r.sock"),
            "--test-socket",
            str(missing / "podman.sock"),
            "--test-scratch",
            str(tmp_path),
        ],
    )

    assert result.exit_code == 2
    assert f"--test-socket's directory {missing} isn't a directory." in result.output
    assert recording.sockets == []


def test_a_test_scratch_that_cant_be_mounted_at_its_own_path_exits_2_saying_why(
    tmp_path: Path, recording: Runner
) -> None:
    scratch = tmp_path / "a:b"
    scratch.mkdir()

    result = runner.invoke(
        app,
        [
            "runner",
            "--socket",
            str(tmp_path / "r.sock"),
            "--test-socket",
            str(tmp_path / "podman.sock"),
            "--test-scratch",
            str(scratch),
        ],
    )

    assert result.exit_code == 2
    assert "The test Podman can't be mounted into check containers:" in result.output
    assert recording.sockets == []
