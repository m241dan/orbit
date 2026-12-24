import asyncio
import os
from datetime import timedelta
from pathlib import Path

import typer

from orbit import __version__
from orbit.agent.api import resolve_config_dir, resolve_state_dir
from orbit.cli.errors import exit_on
from orbit.cli.joined import Joined, find_running_orbit
from orbit.cli.joining import (
    ClientFiles,
    Discovered,
    joined_client,
    joining_for,
    named_target,
    refuse_state_dir,
)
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
    given = ClientFiles(token_file, ca, cert, key)
    target = named_target(connect, remote, user_config, given)
    if target is None:
        found = _find_running(resolve_state_dir(state, os.environ), given, user_config)
    else:
        refuse_state_dir(ctx, target.flag)
        found = Discovered(target.url, target.files)
    client = joined_client(found.url, joining_for(ctx, found.files, user_config, None))
    with exit_on(_Unreachable):
        report = asyncio.run(_read_report(client, found.url, STATUS_WAIT.total_seconds()))
    typer.echo(format_status_json(report) if as_json else format_status_text(report))


def _find_running(state: Path, given: ClientFiles, config_dir: Path) -> Discovered:
    found = find_running_orbit(state, config_dir, given, messages.TOKEN_REFUSED)
    if found is None:
        typer.echo(NOT_RUNNING, err=True)
        raise typer.Exit(1)
    return found


class _Unreachable(Exception):
    pass


async def _read_report(client: Joined, url: str, seconds: float) -> StatusReport:
    try:
        async with asyncio.timeout(seconds):
            report = await read_status(client, client, CLIENT, url)
    except TimeoutError:
        raise _Unreachable(
            f"The control plane at {url} didn't answer within {seconds:g} seconds."
        ) from None
    finally:
        await client.close()
    if isinstance(report, Failed):
        raise _Unreachable(report.message)
    return report
