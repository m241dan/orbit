"""Agent launcher backed by Kiro's ACP server (``kiro-cli acp``).

Each turn runs ``kiro-cli acp --agent-engine v3`` as a Kiro agent of its own, whose config,
written just before it starts and removed once it ends however it ends, connects it to orbit's MCP
server alone, tells it orbit's rules and its role's instructions, and gives it the orbit tools its
role is granted and the access its workspace level and web access allow. Orbit talks to it over
the Agent Client Protocol: it initializes the connection, opens a new session in the agent's
config, or loads the session a conversation carries on and moves it to that config, waits for
Kiro to report orbit's MCP server connected, so a prompt never spends credits on an agent that
can't reach orbit, and then prompts it, translating Kiro's notifications into
protocol events until the prompt's result or error ends the turn. Once it has, the process is
stopped rather than left to exit on its own, which Kiro takes seconds to do.

Kiro says when its model takes no effort; a notice says so of an agent given one anyway, once per
role in each session. A permission Kiro asks for, which the connection refuses, is recorded on the
current span.
"""

import asyncio
import contextlib
import os
import time
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, get_args

from orbit.agent.application.ports import AgentLaunch, ResumeFailed
from orbit.agent.domain.runtimes import Capabilities, Failure, FullIdRule
from orbit.agent.domain.usage_limits import kiro_failure
from orbit.agent.external.acp_client import AcpClosed, AcpConnection, AcpError
from orbit.agent.external.cli_turns import (
    OTLP_HEADER_VARIABLES,
    CliCommand,
    Conversations,
    crashed,
    started,
)
from orbit.agent.external.kiro_acp_updates import KiroAcpTranslation, McpState
from orbit.agent.external.kiro_agents import KiroAgentFiles, kiro_acp_agent_config
from orbit.execution.cancelling import cancel_and_wait, stop
from orbit.protocol import Effort, Event, Notice, TurnStarted, WorkspaceLevel
from orbit.tracing import current_span

# The engine configs and updates were captured on, rather than whatever Kiro defaults to next.
ACP_ARGS = ("acp", "--agent-engine", "v3")
PROTOCOL_VERSION = 1
# Orbit reads and writes no files and runs no terminals for Kiro.
CLIENT_CAPABILITIES: dict[str, Any] = {
    "fs": {"readTextFile": False, "writeTextFile": False},
    "terminal": False,
}
MCP_WAIT = timedelta(seconds=30)
"""How long a turn waits for Kiro to report orbit's MCP server connected before giving up."""
SETTLED_MCP_STATES: tuple[McpState, ...] = ("connected", "failed")
PERMISSION_METHOD = "session/request_permission"
PERMISSION_REJECTED = "orbit.agent.permission_rejected"
"""The span attribute naming the tool a permission was refused for."""
DEFAULT_MODEL = "auto"
"""The model Kiro picks when given none."""
MISSING_HINT = "Is the Kiro CLI (kiro-cli) installed and on PATH?"

# Kiro resumes sessions, reports credits, and takes every workspace level, web access and
# effort, though a model may ignore the effort; it caps no turns.
CAPABILITIES = Capabilities(
    resume=True,
    usage=True,
    max_turns=False,
    workspace_levels=frozenset(get_args(WorkspaceLevel)),
    web=True,
    effort=frozenset(get_args(Effort)),
)
# Kiro's model ids, such as glm-5 and claude-sonnet-4.5; a bare word, such as opus, is more
# likely a mistyped alias.
FULL_MODEL_IDS = FullIdRule(
    r"[a-z0-9.-]*-[a-z0-9.-]*",
    "of lowercase letters, digits, dots and dashes, with at least one dash",
)
# Orbit's rules, as Claude's agents are told them, naming orbit's tools as Kiro does.
AGENT_RULES = (
    "You are an agent working for orbit, which hands out tasks and verifies the work. Talk to"
    " orbit only through its MCP tools (@orbit)."
)


def kiro_env() -> dict[str, str]:
    """The environment an agent's ``kiro-cli`` runs in: orbit's own, without the OTLP headers it
    may hold, as they may hold the key to orbit's collector, which an agent could leak."""
    return {name: value for name, value in os.environ.items() if name not in OTLP_HEADER_VARIABLES}


def build_session_params(cwd: str, name: str, effort: Effort | None) -> dict[str, Any]:
    """The ``session/new`` params opening a session in ``cwd`` as the Kiro agent ``name``, with
    no MCP servers but the config's, at ``effort`` when it's given."""
    kiro = {"modeId": name, **({"effortLevel": effort} if effort else {})}
    return {"cwd": cwd, "mcpServers": [], "_meta": {"kiro": kiro}}


def read_tool_title(request: dict[str, Any]) -> str:
    """The title of the tool a permission ``request`` asks about, or empty when it gives none."""
    params = request.get("params")
    call = params.get("toolCall") if isinstance(params, dict) else None
    title = call.get("title") if isinstance(call, dict) else None
    return title if isinstance(title, str) else ""


class _EffortNotes:
    """Notes, once per role in each session, that Kiro's model ignores the effort an agent of
    the role was given."""

    def __init__(self) -> None:
        self._told: set[tuple[str, str]] = set()  # Session id and role.

    def note(self, launch: AgentLaunch, model: str) -> list[Event]:
        """The note that ``launch``'s ``model`` ignores its effort, unless its role was told so
        in its session already."""
        role = launch.agent.role
        if (launch.session_id, role) in self._told:
            return []
        self._told.add((launch.session_id, role))
        return [Notice(message=f"kiro's model {model} ignores effort; {role} runs without it.")]


@dataclass(frozen=True)
class _Kiro:
    """How agents run on Kiro: as ``command``, with their configs among ``files``, a model
    ignoring an agent's effort noted by ``effort``."""

    command: tuple[str, ...]
    files: KiroAgentFiles
    effort: _EffortNotes


class KiroAcpRunner(Conversations):
    """Runs agents as Kiro sessions over ACP, connected to orbit, with ``kiro-cli acp`` run as
    ``command``, each agent with its config among ``files``, ``~/.kiro/agents``' by default. Its
    full model ids are those ``full_model_ids`` takes."""

    capabilities = CAPABILITIES
    full_model_ids = FULL_MODEL_IDS

    def __init__(
        self, command: Sequence[str] = ("kiro-cli",), *, files: KiroAgentFiles | None = None
    ) -> None:
        super().__init__()
        self._kiro = _Kiro(tuple(command), files or KiroAgentFiles(), _EffortNotes())

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        """Run the agent as a new Kiro session connected to orbit, as ``launch`` says."""
        async for event in _Turn(self._kiro, launch, launch.agent.id).run():
            yield event

    async def converse(self, turn_id: str, launch: AgentLaunch) -> AsyncIterator[Event]:
        """A turn of the agent's conversation, carrying on the Kiro session it remembers, or
        starting one it remembers from then on. A session Kiro has no saved conversation for
        raises ResumeFailed before the prompt."""
        agent_id = launch.agent.id
        turn = _Turn(self._kiro, launch, turn_id, self.conversation(agent_id))
        try:
            async for event in turn.run():
                yield event
        finally:
            self.remember(agent_id, turn.session_id)

    def failure(self, message: str) -> Failure | None:
        """The failure Kiro's error ``message`` tells, as :func:`kiro_failure` says."""
        return kiro_failure(message)

    def sweep(self, now: datetime) -> None:
        """Remove the configs crashed runs left behind over a day before ``now``."""
        self._kiro.files.sweep(now)


async def _read_next(messages: AsyncIterator[dict[str, Any]]) -> dict[str, Any] | None:
    """The next of ``messages``, or ``None`` once they end."""
    return await anext(messages, None)


async def _read_next_before(
    messages: AsyncIterator[dict[str, Any]], pending: asyncio.Task[Any]
) -> dict[str, Any] | None:
    """The next of ``messages``, or ``None`` once they end or ``pending`` has settled with none
    that arrived before its response left."""
    next_message = asyncio.ensure_future(_read_next(messages))
    try:
        await asyncio.wait({next_message, pending}, return_when=asyncio.FIRST_COMPLETED)
        if not next_message.done():
            # A message queued before the response arrived comes through in one step.
            await asyncio.sleep(0)
        return next_message.result() if next_message.done() else None
    finally:
        if not next_message.done():
            await stop(next_message)


class _Exchange:
    """The ACP ``connection`` to Kiro as ``launch``'s agent, its notifications translated by
    ``translation`` into the agent's events."""

    def __init__(
        self, connection: AcpConnection, translation: KiroAcpTranslation, launch: AgentLaunch
    ) -> None:
        self.connection = connection
        self.translation = translation
        self.launch = launch

    def send(self, method: str, params: dict[str, Any]) -> asyncio.Task[dict[str, Any]]:
        """The request ``method`` with ``params``, under way."""
        return asyncio.create_task(self.connection.request(method, params))

    async def ask(self, method: str, params: dict[str, Any]) -> tuple[dict[str, Any], list[Event]]:
        """The result of the request ``method`` with ``params``, and the events of the
        notifications that arrived meanwhile."""
        pending = self.send(method, params)
        events = [event async for event in self.stream(pending)]
        return await pending, events

    async def stream(
        self, pending: asyncio.Task[Any], until: Callable[[], bool] = lambda: False
    ) -> AsyncIterator[Event]:
        """The events of the notifications that arrive until ``pending`` settles, or ``until``
        holds, stopping ``pending`` if this ends first."""
        messages = self.connection.messages()
        try:
            while (
                not until() and (message := await _read_next_before(messages, pending)) is not None
            ):
                for event in self.read(message):
                    yield event
        except BaseException:
            await cancel_and_wait(pending)
            raise

    async def settle_mcp(self) -> list[Event]:
        """The events of the notifications that arrive until Kiro reports orbit's MCP server
        connected or failed, for up to :data:`MCP_WAIT`.

        Raises RuntimeError, naming the server's URL, unless it connects within the wait, before
        Kiro's output ends.
        """
        deadline = asyncio.create_task(asyncio.sleep(MCP_WAIT.total_seconds()))
        try:
            events = [event async for event in self.stream(deadline, self._is_mcp_settled)]
        finally:
            deadline.cancel()
        if self.translation.mcp_state != "connected":
            raise RuntimeError(f"Kiro couldn't connect to orbit's MCP server at {self.launch.url}")
        return events

    def read(self, message: dict[str, Any]) -> list[Event]:
        """The events Kiro's ``message`` completes, as the agent's, recording a permission it
        was refused on the current span."""
        if message.get("method") == PERMISSION_METHOD:
            current_span().set_attributes({PERMISSION_REJECTED: read_tool_title(message)})
        return [self.own(event) for event in self.translation.feed(message)]

    def own(self, event: Event) -> Event:
        """``event``, as the agent's."""
        return event.model_copy(update={"agent_id": self.launch.agent.id})

    def _is_mcp_settled(self) -> bool:
        """Whether Kiro has reported orbit's MCP server connected or failed."""
        return self.translation.mcp_state in SETTLED_MCP_STATES


class _Turn:
    """One run of Kiro, as ``kiro`` runs it, as ``launch``'s agent, in turn ``turn_id``: the
    session ``resumed`` carried on, or a new one, noting its id, prompted once."""

    def __init__(
        self, kiro: _Kiro, launch: AgentLaunch, turn_id: str, resumed: str | None = None
    ) -> None:
        self._kiro = kiro
        self._launch = launch
        self._turn_id = turn_id
        self._resumed = resumed
        self.session_id: str | None = None

    async def run(self) -> AsyncIterator[Event]:
        yield TurnStarted(turn_id=self._turn_id, agent_id=self._launch.agent.id)
        # However the turn ends, leaving the stack stops Kiro and whatever it started, without
        # waiting for it to exit on its own, then removes its config.
        async with contextlib.AsyncExitStack() as stack:
            name = self._configure(stack)
            process = await self._start(stack)
            connection = await stack.enter_async_context(AcpConnection.open(process))
            exchange = _Exchange(connection, KiroAcpTranslation(self._turn_id), self._launch)
            try:
                async for event in self._converse(exchange, name):
                    yield event
            except AcpClosed:
                status = await process.wait()
                raise crashed("kiro-cli", status, connection.read_stderr()) from None

    async def _start(self, stack: contextlib.AsyncExitStack) -> asyncio.subprocess.Process:
        """The running ``kiro-cli acp``, stopped when ``stack`` closes."""
        args = (*self._kiro.command, *ACP_ARGS)
        command = CliCommand(args, kiro_env(), self._launch.cwd, MISSING_HINT)
        return await started(stack, command, asyncio.subprocess.PIPE)

    def _configure(self, stack: contextlib.AsyncExitStack) -> str:
        """Write the agent's config, removed when ``stack`` closes; returns the name Kiro knows
        it by."""
        config = kiro_acp_agent_config(AGENT_RULES, self._launch)
        files = self._kiro.files
        try:
            name = files.write(self._launch.agent.id, config)
        except OSError as error:
            raise RuntimeError(f"Couldn't write the agent's Kiro config: {error}") from None
        stack.callback(files.remove, name)
        return name

    async def _converse(self, exchange: _Exchange, name: str) -> AsyncIterator[Event]:
        """The turn's events, over ``exchange``, in its session as the Kiro agent ``name``."""
        _, initialized = await exchange.ask(
            "initialize",
            {"protocolVersion": PROTOCOL_VERSION, "clientCapabilities": CLIENT_CAPABILITIES},
        )
        opened = await self._open(exchange, name)
        settled = await exchange.settle_mcp()
        for event in [*initialized, *opened, *settled, *self._effort_notes(exchange.translation)]:
            yield event
        async for event in self._prompt(exchange):
            yield event

    async def _open(self, exchange: _Exchange, name: str) -> list[Event]:
        """The events of opening the turn's session as the Kiro agent ``name``: the one it
        resumes, or a new one."""
        if self._resumed is None:
            return await self._open_new(exchange, name)
        return await self._load(exchange, name, self._resumed)

    async def _open_new(self, exchange: _Exchange, name: str) -> list[Event]:
        """The events of opening a new session as the Kiro agent ``name``, noting its id and
        model."""
        params = build_session_params(self._launch.cwd, name, self._launch.settings.effort)
        result, events = await exchange.ask("session/new", params)
        exchange.translation.note_session(result)
        session_id = result.get("sessionId")
        self.session_id = session_id if isinstance(session_id, str) else None
        return events

    async def _load(self, exchange: _Exchange, name: str, session_id: str) -> list[Event]:
        """The events of loading the saved session ``session_id`` and moving it to the Kiro
        agent ``name``, whose prompt, model and MCP token it then runs with, noting its model.
        Kiro ignores a mode given on load.

        Raises ResumeFailed when Kiro replays no history, as it makes an empty session for an id
        it has no saved conversation for.
        """
        params = {"sessionId": session_id, "cwd": self._launch.cwd, "mcpServers": []}
        result, loaded = await exchange.ask("session/load", params)
        if not exchange.translation.replayed:
            raise ResumeFailed(f"Kiro has no saved conversation {session_id}")
        exchange.translation.note_session(result)
        self.session_id = session_id
        _, moved = await exchange.ask("session/set_mode", {"sessionId": session_id, "modeId": name})
        return [*loaded, *moved]

    async def _prompt(self, exchange: _Exchange) -> AsyncIterator[Event]:
        """The events of prompting the session, ending with the turn's end."""
        params = {
            "sessionId": self.session_id,
            "prompt": [{"type": "text", "text": self._launch.prompt}],
        }
        began = time.monotonic()
        prompting = exchange.send("session/prompt", params)
        async for event in exchange.stream(prompting):
            yield event
        try:
            result = await prompting
        except AcpError as error:
            ending = exchange.translation.fail(error)
        else:
            elapsed = timedelta(seconds=time.monotonic() - began)
            ending = exchange.translation.finish(result, elapsed)
        for event in ending:
            yield exchange.own(event)

    def _effort_notes(self, translation: KiroAcpTranslation) -> list[Event]:
        """The note that the agent's model ignores its effort, if it has one and
        ``translation`` shows the session's model takes none, unless its role was told so in its
        session already."""
        if not (self._launch.settings.effort and translation.ignores_effort):
            return []
        return self._kiro.effort.note(self._launch, translation.model or DEFAULT_MODEL)
