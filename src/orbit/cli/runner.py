"""orbit runner: the one process holding Podman, serving the runner's requests on a Unix
socket."""

import asyncio
import contextlib
import os
from collections.abc import Callable
from ipaddress import IPv4Network
from pathlib import Path
from typing import Annotated

import typer

from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.runner_networks import (
    DEFAULT_RUN_SUBNETS,
    GatewaySettings,
    check_runner_id,
    parse_run_subnets,
)
from orbit.agent.external.meminfo import read_memory_capacity
from orbit.agent.external.podman_runner import PodmanFailed, PodmanRunner
from orbit.agent.external.runner_server import serve_runner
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
    typer.Option("--podman-url", metavar="URL", help="Pass --url URL to every Podman call."),
]

OwnerIdOption = Annotated[
    int,
    typer.Option(
        "--owner-id",
        metavar="N",
        min=0,
        help="The id that owns the runner's roots as its Podman sees them; mapped containers run"
        " their user as it. 0 for a rootful runner.",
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
) -> None:
    """Serve the runner's requests on a Unix socket, the one process that talks to Podman.

    Containers may bind only from the root directories given, and inside them; with none, no
    binds. Ctrl+C stops it, removing the socket.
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
    command = (podman, *(("--url", podman_url) if podman_url else ()))
    podman_runner = PodmanRunner(command, runner_id, roots, owner_id=owner_id, gateway=gateway)
    _serve(socket, podman_runner, _choose_capacity(memory_mb))


def _choose_capacity(memory_mb: int | None) -> Callable[[], Memory | None]:
    """What finds the memory the runner can give containers: ``memory_mb`` MB, --memory-mb,
    when given, else what its cgroup or the machine says."""
    if memory_mb is None:
        return read_memory_capacity
    capacity = convert_megabytes(memory_mb)
    return lambda: capacity


def _check_runner_id(runner_id: str) -> None:
    """Exit with status 2 if --id, ``runner_id``, names no network: it holds a ``-``, which
    would let two runners' run networks share a name, or isn't one word Podman takes."""
    if check_runner_id(runner_id):
        typer.echo(
            f"--id {runner_id!r} isn't letters, digits, '_' and '.', starting with a letter or"
            " digit: a '-' would let two runners' run networks share a name.",
            err=True,
        )
        raise typer.Exit(2)


def _parse_run_subnets(run_subnets: str) -> IPv4Network:
    """The pool --run-subnets, ``run_subnets``, names.

    Exits with status 2 if it isn't an IPv4 CIDR holding two /24s or more.
    """
    try:
        return parse_run_subnets(run_subnets)
    except ValueError as error:
        typer.echo(f"--run-subnets takes an IPv4 CIDR such as 10.213.0.0/16: {error}", err=True)
        raise typer.Exit(2) from None


def _resolve_roots(given: dict[str, Path | None]) -> list[str]:
    """The real paths of the root directories ``given``, by their options, leaving out those
    not given.

    Exits with status 2 if one isn't a directory.
    """
    for option, root in given.items():
        if root is not None and not root.is_dir():
            typer.echo(f"{option} {root} isn't a directory.", err=True)
            raise typer.Exit(2)
    return [os.path.realpath(root) for root in given.values() if root is not None]


def _serve(
    socket: Path, podman_runner: PodmanRunner, find_capacity: Callable[[], Memory | None]
) -> None:
    """Serve on ``socket`` through ``podman_runner``, its capacity what ``find_capacity``
    finds, saying on stdout where once listening, until Ctrl+C.

    Exits with status 2 if it can't listen on ``socket`` or remove the runner's leftovers.
    """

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
        asyncio.run(serve_runner(socket, podman_runner, announce, find_capacity))
