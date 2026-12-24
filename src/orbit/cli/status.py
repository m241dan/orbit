import asyncio
import os
from datetime import timedelta

import typer

from orbit import __version__
from orbit.agent.api import resolve_config_dir
from orbit.cli.errors import exit_on
from orbit.cli.joined import Joined, Seeking, close_after, fail, find_named_or_local, join_found
from orbit.cli.joining import ClientFiles
from orbit.cli.options import (
    CaOption,
    ClientCertOption,
    ClientKeyOption,
    ConfigDirOption,
    JsonOption,
    RemoteOption,
    StateDirOption,
    StatusConnectOption,
    TokenFileOption,
)
from orbit.client import messages
from orbit.headless.exchange_progress import Failed
from orbit.headless.status_report import StatusReport, format_status_json, format_status_text
from orbit.headless.status_run import read_status

STATUS_WAIT = timedelta(seconds=10)

NOT_RUNNING = "No orbit serve is running for this account."

CLIENT = f"orbit-status {__version__}"


def status(
    # #lizard forgives(parameter_count): Typer takes each of the command's options as a parameter.
    ctx: typer.Context,
    as_json: JsonOption = False,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
    connect: StatusConnectOption = None,
    remote: RemoteOption = None,
    token_file: TokenFileOption = None,
    ca: CaOption = None,
    cert: ClientCertOption = None,
    key: ClientKeyOption = None,
) -> None:
    """Show what the control plane orbit serve runs is doing: its workspaces and their
    sessions, the agents running and what turns have cost, today and over its lifetime.

    It asks the orbit serve running here, or the one --connect or --remote names, showing it
    the token or client certificate orbit-tui chat would, and prints the answer, as text or with
    --json as one JSON object. Exits with status 1 if no orbit serve is running here, and 2 if
    the control plane can't be asked: a connection, TLS or credential error, usage totals it
    can't read, or no answer within 10 seconds.
    """
    user_config = resolve_config_dir(config_dir, os.environ)
    seeking = Seeking(
        connect, remote, ClientFiles(token_file, ca, cert, key), messages.TOKEN_REFUSED
    )
    found = find_named_or_local(ctx, state, user_config, seeking)
    if found is None:
        fail(NOT_RUNNING)
    client = join_found(ctx, found, user_config)
    with exit_on(_Unreachable):
        report = asyncio.run(close_after(client, _read_report(client, found.url, STATUS_WAIT)))
    typer.echo(format_status_json(report) if as_json else format_status_text(report))


class _Unreachable(Exception):
    pass


async def _read_report(client: Joined, url: str, wait: timedelta) -> StatusReport:
    seconds = wait.total_seconds()
    try:
        async with asyncio.timeout(seconds):
            report = await read_status(client, client, CLIENT, url)
    except TimeoutError:
        raise _Unreachable(
            f"The control plane at {url} didn't answer within {seconds:g} seconds."
        ) from None
    if isinstance(report, Failed):
        raise _Unreachable(report.message)
    return report
