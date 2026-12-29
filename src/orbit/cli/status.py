import asyncio
import os
from datetime import UTC, datetime, timedelta

import typer

from orbit import __version__
from orbit.agent.api import resolve_config_dir
from orbit.cli.errors import exit_on, fail
from orbit.cli.finding import Seeking, Targets, find_control_plane, word_no_serve
from orbit.cli.joined import Joined, close_after, join_found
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
from orbit.headless.exchange import Channel, Greeting
from orbit.headless.exchange_progress import Failed
from orbit.headless.status_progress import HELLO_ID
from orbit.headless.status_report import StatusReport, format_status_json, format_status_text
from orbit.headless.status_run import read_status

STATUS_WAIT = timedelta(seconds=10)

NO_SERVE = word_no_serve("orbit status", Targets.LOCAL_OR_NAMED)

CLIENT = f"orbit-status {__version__}"
GREETING = Greeting(CLIENT, HELLO_ID)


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
    sessions, the agents running, its background tests (how many may run at once and each
    workspace's background sets) and what turns have cost, today and over its lifetime.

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
    found = find_control_plane(ctx, state, user_config, seeking)
    if found is None:
        fail(NO_SERVE)
    client = join_found(found, user_config)
    with exit_on(_Unreachable):
        report = asyncio.run(close_after(client, _read_report(client, found.url, STATUS_WAIT)))
    now = datetime.now(UTC)
    typer.echo(format_status_json(report) if as_json else format_status_text(report, now=now))


class _Unreachable(Exception):
    pass


async def _read_report(client: Joined, url: str, wait: timedelta) -> StatusReport:
    seconds = wait.total_seconds()
    try:
        async with asyncio.timeout(seconds):
            report = await read_status(Channel(client, client, GREETING), url)
    except TimeoutError:
        raise _Unreachable(
            f"The control plane at {url} didn't answer within {seconds:g} seconds."
        ) from None
    if isinstance(report, Failed):
        raise _Unreachable(report.message)
    return report
