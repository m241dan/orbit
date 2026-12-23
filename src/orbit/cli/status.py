import asyncio
import os
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path
from typing import Protocol

import typer

from orbit import __version__
from orbit.agent.api import resolve_config_dir, resolve_state_dir
from orbit.cli.errors import exit_on, read_configured
from orbit.cli.joining import (
    LOCAL_ERRORS,
    ClientFiles,
    Discovered,
    discover_control_plane,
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
from orbit.cli.status_report import StatusReport, status_json, status_report, status_text
from orbit.client import HandshakeRefused, TokenRejected, messages
from orbit.execution.cancelling import stop
from orbit.protocol import (
    CONTROL_PLANE_STREAM,
    PROTOCOL_VERSION,
    AgentsChanged,
    Catalog,
    CommandEnvelope,
    CommandRefused,
    Connected,
    Ended,
    ErrorOccurred,
    Event,
    EventEnvelope,
    HandshakeFailed,
    Hello,
    Link,
    LinkState,
    ProtocolError,
    Reconnecting,
    Session,
    Stopped,
    TokenRefused,
    UsageTotals,
    Watch,
    Welcome,
)

STATUS_WAIT = timedelta(seconds=10)

NOT_RUNNING = "No orbit serve is running for this account."

_HELLO = CommandEnvelope(
    command_id="status",
    payload=Hello(client=f"orbit-status {__version__}", protocol_version=PROTOCOL_VERSION),
)
_WATCH = CommandEnvelope(command_id="watch", payload=Watch(streams=(CONTROL_PLANE_STREAM,)))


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
        found = _running(resolve_state_dir(state, os.environ), given, user_config)
    else:
        refuse_state_dir(ctx, target.flag)
        found = Discovered(target.url, target.files)
    client = joined_client(found.url, joining_for(ctx, found.files, user_config, None))
    with exit_on(_Unreachable):
        report = asyncio.run(_reported(client, found.url, STATUS_WAIT.total_seconds()))
    typer.echo(status_json(report) if as_json else status_text(report))


def _running(state: Path, given: ClientFiles, config_dir: Path) -> Discovered:
    refused = messages.TOKEN_REFUSED.format(path=given.token_path(config_dir))
    with (
        exit_on(TokenRejected, message=lambda _: refused),
        exit_on(HandshakeRefused, *LOCAL_ERRORS),
    ):
        found = read_configured(lambda: discover_control_plane(state, given, config_dir))
    if found is None:
        typer.echo(NOT_RUNNING, err=True)
        raise typer.Exit(1)
    return found


class _Unreachable(Exception):
    pass


class _Client(Session, Link, Protocol):
    pass


type _Item = EventEnvelope | LinkState | None


async def _reported(client: _Client, url: str, seconds: float) -> StatusReport:
    try:
        async with asyncio.timeout(seconds):
            return await _asked(client, url)
    except TimeoutError:
        raise _Unreachable(
            f"The control plane at {url} didn't answer within {seconds:g} seconds."
        ) from None
    finally:
        await client.close()


async def _asked(client: _Client, url: str) -> StatusReport:
    items: asyncio.Queue[_Item] = asyncio.Queue()
    client.watch(items.put_nowait)
    pumping = asyncio.create_task(_pumped(client, items))
    try:
        await client.send(_HELLO)
        await client.send(_WATCH)
        answers = _Answers()
        while (report := answers.report(url)) is None:
            answers = answers.taking(await items.get(), url)
        return report
    finally:
        await stop(pumping)


async def _pumped(client: _Client, items: asyncio.Queue[_Item]) -> None:
    with suppress(ProtocolError):
        async for envelope in client.events():
            items.put_nowait(envelope)
    items.put_nowait(None)


@dataclass(frozen=True)
class _Answers:
    welcome: Welcome | None = None
    catalog: Catalog | None = None
    agents: AgentsChanged | None = None
    totals: UsageTotals | None = None

    def report(self, url: str) -> StatusReport | None:
        welcome, catalog, agents, totals = self.welcome, self.catalog, self.agents, self.totals
        if welcome is None or catalog is None or agents is None or totals is None:
            return None
        return status_report(welcome, catalog, agents, totals, url)

    def taking(self, item: _Item, url: str) -> _Answers:
        if item is None:
            raise _Unreachable(
                f"The connection to the control plane at {url} closed before it answered."
            )
        if not isinstance(item, EventEnvelope):
            return self._linked(item)
        if isinstance(item.payload, CommandRefused):
            raise _Unreachable(item.payload.message)
        return self._with(item.payload)

    def _linked(self, state: LinkState) -> _Answers:
        failure = _link_failure(state)
        if failure is not None:
            raise _Unreachable(failure)
        return self

    def _with(self, event: Event) -> _Answers:
        match event:
            case Welcome():
                return replace(self, welcome=event)
            case Catalog():
                return replace(self, catalog=event)
            case AgentsChanged():
                return replace(self, agents=event)
            case UsageTotals():
                return replace(self, totals=event)
            case ErrorOccurred():
                return self._erred(event)
        return self

    def _erred(self, error: ErrorOccurred) -> _Answers:
        if self.agents is None or self.totals is not None:
            return self
        raise _Unreachable(f"The control plane couldn't read its usage totals: {error.message}")


def _link_failure(state: LinkState) -> str | None:
    if isinstance(state, Connected):
        return None
    if isinstance(state, TokenRefused | HandshakeFailed):
        return state.message
    return _lost(state)


def _lost(state: Ended | Stopped | Reconnecting) -> str:
    if isinstance(state, Ended):
        because = f": {state.reason}." if state.reason else "."
        return f"The connection to the control plane at {state.url} ended{because}"
    if isinstance(state, Stopped):
        return f"The control plane at {state.url} is shutting down."
    return f"Can't reach the control plane at {state.url}."
