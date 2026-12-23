import asyncio
import contextlib
import os
from collections.abc import Callable
from ipaddress import IPv4Network
from pathlib import Path
from typing import Annotated

import typer

from orbit.agent.api import (
    DEFAULT_RUN_SUBNETS,
    GatewaySettings,
    LocalRegistries,
    Memory,
    PathUnreadable,
    PodmanFailed,
    PodmanForTests,
    PodmanRunner,
    Registries,
    RemoteRegistries,
    RunnerSettings,
    check_auth_file,
    check_runner_id,
    check_test_podman,
    convert_megabytes,
    has_logins,
    parse_run_subnets,
    read_memory_capacity,
    read_real_path,
    serve_runner,
    word_unreadable_auth_file,
)
from orbit.cli.errors import exit_on

SocketOption = Annotated[
    Path,
    typer.Option(
        "--socket",
        metavar="PATH",
        help="The Unix socket to serve on, made readable by this user alone; a stale socket"
        " there is replaced, one another runner listens on or anything else refused.",
    ),
]
CheckoutsOption = Annotated[
    Path | None,
    typer.Option("--checkouts", metavar="DIR", help="A root containers may bind checkouts from."),
]
HomesOption = Annotated[
    Path | None,
    typer.Option("--homes", metavar="DIR", help="A root containers may bind homes from."),
]
MirrorsOption = Annotated[
    Path | None,
    typer.Option("--mirrors", metavar="DIR", help="A root containers may bind mirrors from."),
]
WorkspacesOption = Annotated[
    Path | None,
    typer.Option("--workspaces", metavar="DIR", help="A root containers may bind workspaces from."),
]
ContractsOption = Annotated[
    Path | None,
    typer.Option("--contracts", metavar="DIR", help="A root containers may bind contracts from."),
]
RunnerIdOption = Annotated[
    str,
    typer.Option(
        "--id",
        help="The runner's id, the orbit.runner label on every container it starts, of letters,"
        " digits, '_' and '.' but no '-'; at start it removes the containers carrying it.",
    ),
]
PodmanOption = Annotated[
    str, typer.Option("--podman", metavar="PROGRAM", help="The Podman program to run.")
]
PodmanUrlOption = Annotated[
    str | None,
    typer.Option(
        "--podman-url",
        metavar="URL",
        help="Pass --url URL to every Podman call; that Podman's registries are then left alone.",
    ),
]
AuthFileOption = Annotated[
    Path | None,
    typer.Option(
        "--auth-file",
        metavar="PATH",
        help="Registry logins for Podman, its REGISTRY_AUTH_FILE, when the file isn't empty.",
    ),
]

OwnerIdOption = Annotated[
    int,
    typer.Option(
        "--owner-id",
        metavar="N",
        min=0,
        help="The id that owns the runner's roots as its Podman sees them; mapped containers run"
        " their user as it. 0 for a runner whose root is the owner's user in the default rootless"
        " namespace.",
    ),
]

GatewayImageOption = Annotated[
    str | None,
    typer.Option(
        "--gateway-image",
        metavar="REF",
        help="The image the runner's gateway runs orbit egress from; without it, the runner"
        " refuses to start a gateway.",
    ),
]
RunSubnetsOption = Annotated[
    str,
    typer.Option(
        "--run-subnets",
        metavar="CIDR",
        help="The IPv4 pool the runner's egress network and each workspace's run network take a"
        " /24 from.",
    ),
]
MemoryOption = Annotated[
    int | None,
    typer.Option(
        "--memory-mb",
        metavar="N",
        min=1,
        help="The memory, in MB, the runner says it can give containers; by default its own"
        " cgroup's memory.max, else the machine's memory.",
    ),
]
TestSocketOption = Annotated[
    Path | None,
    typer.Option(
        "--test-socket",
        metavar="PATH",
        help="The API socket of a Podman for tests, its directory mounted at its own path into"
        " the check containers that ask for it, and no others; with --test-scratch.",
    ),
]
TestScratchOption = Annotated[
    Path | None,
    typer.Option(
        "--test-scratch",
        metavar="DIR",
        help="The scratch directory the test Podman's tests share with it, mounted at its own"
        " path beside --test-socket's.",
    ),
]


def start_runner(
    # #lizard forgives(parameter_count): Typer takes each of the command's options as a parameter.
    socket: SocketOption,
    checkouts: CheckoutsOption = None,
    homes: HomesOption = None,
    mirrors: MirrorsOption = None,
    workspaces: WorkspacesOption = None,
    contracts: ContractsOption = None,
    runner_id: RunnerIdOption = "local",
    podman: PodmanOption = "podman",
    podman_url: PodmanUrlOption = None,
    owner_id: OwnerIdOption = 0,
    gateway_image: GatewayImageOption = None,
    run_subnets: RunSubnetsOption = str(DEFAULT_RUN_SUBNETS),
    memory_mb: MemoryOption = None,
    test_socket: TestSocketOption = None,
    test_scratch: TestScratchOption = None,
    auth_file: AuthFileOption = None,
) -> None:
    """Serve the runner's requests on a Unix socket, the one process that talks to Podman.

    Containers may bind only from the root directories given, and inside them; with none, no
    binds. With --test-socket and --test-scratch, the check containers that ask for it, and
    only those, get that test Podman. Orbit serve sets the registries of its own Podman, in
    /etc/containers/registries.conf.d/90-orbit.conf, but not a remote one's, --podman-url's.
    Ctrl+C stops it, removing the socket.
    """
    _check_runner_id(runner_id)
    roots = _resolve_roots(
        {
            "--checkouts": checkouts,
            "--homes": homes,
            "--mirrors": mirrors,
            "--workspaces": workspaces,
            "--contracts": contracts,
        }
    )
    gateway = GatewaySettings(gateway_image, _parse_run_subnets(run_subnets))
    test_podman = _resolve_test_podman(test_socket, test_scratch)
    command = (podman, *(("--url", podman_url) if podman_url else ()))
    settings = RunnerSettings(owner_id, gateway, test_podman, _find_auth_file(auth_file))
    podman_runner = PodmanRunner(command, runner_id, roots, settings)
    registries = RemoteRegistries() if podman_url else LocalRegistries()
    _serve(socket, podman_runner, _choose_capacity(memory_mb), registries)


def _find_auth_file(auth_file: Path | None) -> str | None:
    if auth_file is None:
        return None
    try:
        real_path = read_real_path(auth_file)
    except PathUnreadable as error:
        typer.echo(word_unreadable_auth_file(str(auth_file), error.reason), err=True)
        raise typer.Exit(2) from None
    if real_path is None or not has_logins(real_path.file.mode, real_path.size):
        return None
    reason = check_auth_file(str(auth_file), real_path.entries, os.getuid())
    if reason is not None:
        typer.echo(reason, err=True)
        raise typer.Exit(2)
    return real_path.path


def _choose_capacity(memory_mb: int | None) -> Callable[[], Memory | None]:
    if memory_mb is None:
        return read_memory_capacity
    capacity = convert_megabytes(memory_mb)
    return lambda: capacity


def _check_runner_id(runner_id: str) -> None:
    if check_runner_id(runner_id):
        typer.echo(
            f"--id {runner_id!r} isn't letters, digits, '_' and '.', starting with a letter or"
            " digit: a '-' would let two runners' run networks share a name.",
            err=True,
        )
        raise typer.Exit(2)


def _parse_run_subnets(run_subnets: str) -> IPv4Network:
    try:
        return parse_run_subnets(run_subnets)
    except ValueError as error:
        typer.echo(f"--run-subnets takes an IPv4 CIDR such as 10.213.0.0/16: {error}", err=True)
        raise typer.Exit(2) from None


def _resolve_test_podman(socket: Path | None, scratch: Path | None) -> PodmanForTests | None:
    if socket is None and scratch is None:
        return None
    if socket is None or scratch is None:
        typer.echo("--test-socket and --test-scratch go together: give both or neither.", err=True)
        raise typer.Exit(2)
    socket_directory, real_scratch = _resolve_roots(
        {"--test-socket's directory": socket.parent, "--test-scratch": scratch}
    )
    test_podman = PodmanForTests(os.path.join(socket_directory, socket.name), real_scratch)
    reasons = check_test_podman(test_podman)
    if reasons:
        typer.echo(
            f"The test Podman can't be mounted into check containers: {reasons[0]}", err=True
        )
        raise typer.Exit(2)
    return test_podman


def _resolve_roots(given: dict[str, Path | None]) -> list[str]:
    for option, root in given.items():
        if root is not None and not root.is_dir():
            typer.echo(f"{option} {root} isn't a directory.", err=True)
            raise typer.Exit(2)
    return [os.path.realpath(root) for root in given.values() if root is not None]


def _serve(
    socket: Path,
    podman_runner: PodmanRunner,
    find_capacity: Callable[[], Memory | None],
    registries: Registries,
) -> None:
    def announce(served: str) -> None:
        typer.echo(f"orbit runner listening on {served}")

    def describe_unlistenable(error: OSError) -> str:
        return f"Can't listen on {socket}: {error.strerror or error}"

    def describe_failed(error: PodmanFailed) -> str:
        return f"Can't remove the runner's leftover containers: {error}"

    with (
        exit_on(OSError, message=describe_unlistenable),
        exit_on(PodmanFailed, message=describe_failed),
        contextlib.suppress(KeyboardInterrupt),
    ):
        asyncio.run(serve_runner(socket, podman_runner, announce, find_capacity, registries))
