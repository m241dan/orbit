import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, Self, get_args

from orbit.agent.application.ports import (
    AgentLaunch,
    LaunchPlan,
    ResumeFailed,
    RunningProcess,
    Spawner,
)
from orbit.agent.domain.agent_errors import word_mcp_unreachable
from orbit.agent.domain.effort_notes import EffortTold, EffortUse, note_ignored_effort
from orbit.agent.domain.inherited_env import build_agent_env
from orbit.agent.domain.runtimes import (
    Capabilities,
    Failure,
    FullIdRule,
    RuntimeDescription,
    describe_missing_executable,
)
from orbit.agent.domain.tools import name_orbit_tools
from orbit.agent.domain.usage_limits import kiro_failure
from orbit.agent.external.acp_client import AcpClosed, AcpConnection, AcpError
from orbit.agent.external.cli_turns import (
    CliCommand,
    Conversations,
    RunnerWiring,
    crashed,
    finish_uncounted,
    started,
)
from orbit.agent.external.kiro_acp_updates import KiroAcpTranslation, McpState, UnexpectedOutput
from orbit.agent.external.kiro_agents import (
    KiroAgentFiles,
    build_kiro_acp_agent_config,
    build_kiro_home_files,
    kiro_tool_name,
    name_contained_config,
)
from orbit.agent.external.kiro_forwarding import (
    CONTAINED_FORWARDING,
    KiroForwarding,
    start_forwarder,
)
from orbit.execution.cancelling import cancel_and_wait, stop, waited_out
from orbit.execution.racing import read_next_before
from orbit.execution.sleeping import sleep_for
from orbit.protocol import Effort, Event, TurnEndReason, TurnStarted, WorkspaceLevel
from orbit.protocol.attachments import AttachmentKind
from orbit.tracing import AttributeKey, RecordName, Telemetry, current_span

_ENGINE_CAPTURED_ON = "v3"
ACP_ARGS = ("acp", "--agent-engine", _ENGINE_CAPTURED_ON)
PROTOCOL_VERSION = 1
CLIENT_CAPABILITIES: dict[str, Any] = {
    "fs": {"readTextFile": False, "writeTextFile": False},
    "terminal": False,
}
MCP_WAIT = timedelta(seconds=30)
CANCEL_GRACE = timedelta(seconds=5)
SETTLED_MCP_STATES: tuple[McpState, ...] = ("connected", "failed")
PERMISSION_METHOD = "session/request_permission"
DEFAULT_MODEL = "auto"
READ_ONLY_TOOLS = (
    "read",
    "fs_read",
    "glob",
    "grep",
    "read_file",
    "list_directory",
    "file_search",
    "grep_search",
)
type PromptSent = Literal["unsent", "sent"]
DESCRIPTION = RuntimeDescription("Kiro", "kiro-cli")
MISSING_HINT = describe_missing_executable(DESCRIPTION)

_PROBED_ATTACHMENT_KINDS: frozenset[AttachmentKind] = frozenset({"text"})
CAPABILITIES = Capabilities(
    resume=True,
    usage=True,
    max_turns=False,
    workspace_levels=frozenset(get_args(WorkspaceLevel)),
    web=True,
    effort=frozenset(get_args(Effort)),
    attachments=_PROBED_ATTACHMENT_KINDS,
)
FULL_MODEL_IDS = FullIdRule(
    r"[a-z0-9.-]*-[a-z0-9.-]*",
    "of lowercase letters, digits, dots and dashes, with at least one dash",
)
AGENT_RULES = (
    "You are an agent working for orbit, which hands out tasks and verifies the work. Talk to"
    " orbit only through its MCP tools (@orbit)."
)


def build_session_params(cwd: str, name: str, effort: Effort | None) -> dict[str, Any]:
    kiro = {"modeId": name, **({"effortLevel": effort} if effort else {})}
    return {"cwd": cwd, "mcpServers": [], "_meta": {"kiro": kiro}}


def build_kiro_env() -> dict[str, str]:
    return build_agent_env({})


def read_tool_title(request: dict[str, Any]) -> str:
    params = request.get("params")
    call = params.get("toolCall") if isinstance(params, dict) else None
    title = call.get("title") if isinstance(call, dict) else None
    return title if isinstance(title, str) else ""


@dataclass(frozen=True)
class _Kiro:
    command: tuple[str, ...]
    spawner: Spawner
    files: KiroAgentFiles
    note_effort: Callable[[EffortUse], list[Event]]
    forwarding: KiroForwarding
    telemetry: Telemetry


class KiroAcpRunner(Conversations):
    capabilities = CAPABILITIES
    orbit_tools = name_orbit_tools(kiro_tool_name)
    read_only_tools = READ_ONLY_TOOLS
    full_model_ids = FULL_MODEL_IDS
    description = DESCRIPTION

    def __init__(
        self,
        command: Sequence[str] = (DESCRIPTION.executable,),
        *,
        spawner: Spawner,
        telemetry: Telemetry,
        files: KiroAgentFiles | None = None,
        forwarding: KiroForwarding = CONTAINED_FORWARDING,
    ) -> None:
        super().__init__()
        self._effort_told: EffortTold = frozenset()
        self._kiro = _Kiro(
            tuple(command),
            spawner,
            files or KiroAgentFiles(),
            self._note_effort,
            forwarding,
            telemetry,
        )

    @classmethod
    def build(cls, wiring: RunnerWiring) -> Self:
        """A runner whose agents start through ``wiring``'s spawner, having swept away the
        configs crashed runs left behind before any of its agents starts."""
        runner = cls(spawner=wiring.spawner, telemetry=wiring.telemetry)
        runner.sweep(wiring.clock())
        return runner

    def _note_effort(self, use: EffortUse) -> list[Event]:
        notes = note_ignored_effort(self._effort_told, use)
        self._effort_told = notes.told
        return list(notes.notices)

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        """The agent's run, remembering the Kiro session it opens for :meth:`resume_agent`."""
        self.set_conversation(launch.agent.id, None)
        async for event in self._carry_on(launch.agent.id, launch, None):
            yield event

    async def resume_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        """The agent's run carried on from the Kiro session it opened. Raises
        :class:`ResumeFailed` when there's none, or Kiro has no saved conversation for it."""
        agent_id = launch.agent.id
        resumed = self.conversation(agent_id)
        if resumed is None:
            raise ResumeFailed(f"{agent_id} has no Kiro session to resume")
        async for event in self._carry_on(agent_id, launch, resumed):
            yield event

    async def converse(self, turn_id: str, launch: AgentLaunch) -> AsyncIterator[Event]:
        """A turn of the agent's conversation, carrying on the Kiro session it remembers. Raises
        :class:`ResumeFailed` before the prompt when Kiro has no saved conversation for that
        session."""
        async for event in self._carry_on(turn_id, launch, self.conversation(launch.agent.id)):
            yield event

    async def _carry_on(
        self, turn_id: str, launch: AgentLaunch, resumed: str | None
    ) -> AsyncIterator[Event]:
        agent_id = launch.agent.id
        turn = _Turn(self._kiro, launch, turn_id, resumed)
        try:
            async for event in turn.run():
                yield event
        finally:
            self.remember(agent_id, turn.find_kept_session())

    def failure(self, message: str) -> Failure | None:
        return kiro_failure(message)

    def build_home_files(self, launch: LaunchPlan) -> dict[str, str]:
        config = build_kiro_acp_agent_config(AGENT_RULES, launch, self._kiro.forwarding.url)
        return build_kiro_home_files(name_contained_config(launch.agent.id), config)

    def sweep(self, now: datetime) -> None:
        self._kiro.files.sweep(now)


class _Exchange:
    def __init__(
        self,
        connection: AcpConnection,
        translation: KiroAcpTranslation,
        launch: AgentLaunch,
        kiro: _Kiro,
    ) -> None:
        self.connection = connection
        self.translation = translation
        self.launch = launch
        self.url = kiro.forwarding.url
        self.telemetry = kiro.telemetry

    def send(self, method: str, params: dict[str, Any]) -> asyncio.Task[dict[str, Any]]:
        return asyncio.create_task(self.connection.request(method, params))

    async def ask(self, method: str, params: dict[str, Any]) -> tuple[dict[str, Any], list[Event]]:
        pending = self.send(method, params)
        events = [event async for event in self.stream(pending)]
        return await pending, events

    async def stream(
        self, pending: asyncio.Future[Any], until: Callable[[], bool] = lambda: False
    ) -> AsyncIterator[Event]:
        """The events of the notifications that arrive until ``pending`` settles, or ``until``
        holds, cancelling ``pending`` if this fails or is cancelled first."""
        messages = self.connection.read_messages()
        try:
            while (
                not until() and (message := await read_next_before(messages, pending)) is not None
            ):
                for event in self.read(message):
                    yield event
        except BaseException:
            await cancel_and_wait(pending)
            raise

    async def take_in(self, pending: asyncio.Future[Any]) -> None:
        """Feed the translation the notifications that arrive until ``pending`` settles, dropping
        their events and passing over those it can't read."""
        messages = self.connection.read_messages()
        while (message := await read_next_before(messages, pending)) is not None:
            with contextlib.suppress(UnexpectedOutput):
                self.read(message)

    async def settle_mcp(self) -> list[Event]:
        """The events of the notifications that arrive until Kiro reports orbit's MCP server
        connected or failed, for up to :data:`MCP_WAIT`. Raises ``RuntimeError``, with Kiro's
        reason when it gave one, unless it connects within the wait."""
        deadline = asyncio.create_task(sleep_for(MCP_WAIT))
        try:
            events = [event async for event in self.stream(deadline, self._is_mcp_settled)]
        finally:
            await stop(deadline)
        if self.translation.mcp_state != "connected":
            raise RuntimeError(
                word_mcp_unreachable(self.url, self.translation.mcp_error, self.launch.agent.token)
            )
        return events

    def read(self, message: dict[str, Any]) -> list[Event]:
        if message.get("method") == PERMISSION_METHOD:
            current_span().set_attributes(
                {AttributeKey.PERMISSION_REJECTED: read_tool_title(message)}
            )
        try:
            events = self.translation.feed(message)
        except UnexpectedOutput:
            self._record_unexpected(message)
            raise
        return [self.own(event) for event in events]

    def own(self, event: Event) -> Event:
        return event.model_copy(update={"agent_id": self.launch.agent.id})

    def _record_unexpected(self, message: dict[str, Any]) -> None:
        if not self.telemetry.keeps_records:
            return
        attributes = {
            AttributeKey.AGENT_ID: self.launch.agent.id,
            AttributeKey.TURN_ID: self.translation.turn_id,
        }
        self.telemetry.record(RecordName.KIRO_UNEXPECTED_OUTPUT, message, attributes, "warn")

    def _is_mcp_settled(self) -> bool:
        return self.translation.mcp_state in SETTLED_MCP_STATES


def _read_outcome(future: asyncio.Future[Any]) -> None:
    if not future.cancelled():
        future.exception()


class _Turn:
    def __init__(
        self, kiro: _Kiro, launch: AgentLaunch, turn_id: str, resumed: str | None = None
    ) -> None:
        self._kiro = kiro
        self._launch = launch
        self._turn_id = turn_id
        self._resumed = resumed
        self._prompt_sent: PromptSent = "unsent"
        self.session_id: str | None = None

    def find_kept_session(self) -> str | None:
        """The session to remember for the agent's next turn, once its prompt was sent: a new
        session whose turn never began leaves the next turn to open another, and a resumed one
        stays remembered as it was."""
        return self.session_id if self._prompt_sent == "sent" else None

    async def run(self) -> AsyncIterator[Event]:
        """Yield the turn's events, raising the crash error when Kiro's output ends early."""
        yield TurnStarted(turn_id=self._turn_id, agent_id=self._launch.agent.id)
        name = name_contained_config(self._launch.agent.id)
        async with contextlib.AsyncExitStack() as stack:
            forwarder = await start_forwarder(
                stack, self._kiro.spawner, self._kiro.forwarding, self._launch
            )
            if forwarder is not None:
                self._launch.note_own_process(forwarder)
            process = await self._start(stack)
            connection = await stack.enter_async_context(AcpConnection.open(process))
            translation = KiroAcpTranslation(self._turn_id)
            exchange = _Exchange(connection, translation, self._launch, self._kiro)
            try:
                async for event in self._finish_uncounted(exchange, self._converse(exchange, name)):
                    yield event
            except AcpClosed:
                status = await process.wait()
                stderr = connection.read_stderr()
                raise crashed(DESCRIPTION.executable, status, stderr, process.ending) from None

    async def _finish_uncounted(
        self, exchange: _Exchange, events: AsyncIterator[Event]
    ) -> AsyncIterator[Event]:
        """Yield ``events``; stopped or failing before the prompt's result, the turn is finished
        first with the credits Kiro reported so far, if it reported any."""
        try:
            async for event in events:
                yield event
        except asyncio.CancelledError:
            for event in self._end_uncounted(exchange, "cancelled"):
                yield event
            raise
        except Exception:
            for event in self._end_uncounted(exchange, "error"):
                yield event
            raise

    def _end_uncounted(self, exchange: _Exchange, reason: TurnEndReason) -> list[Event]:
        usage = exchange.translation.read_uncounted_usage()
        ending = finish_uncounted(self._launch.note_incomplete_usage, self._turn_id, reason, usage)
        return [exchange.own(event) for event in ending]

    async def _start(self, stack: contextlib.AsyncExitStack) -> RunningProcess:
        """The running ``kiro-cli acp``, stopped when ``stack`` closes."""
        args = (*self._kiro.command, *ACP_ARGS)
        launch = self._launch
        command = CliCommand(
            args,
            build_kiro_env(),
            launch.cwd,
            MISSING_HINT,
            place=launch.place,
            process_tag=launch.process_tag,
        )
        return await started(stack, self._kiro.spawner, command, asyncio.subprocess.PIPE)

    async def _converse(self, exchange: _Exchange, name: str) -> AsyncIterator[Event]:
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
        if self._resumed is None:
            return await self._open_new(exchange, name)
        return await self._load(exchange, name, self._resumed)

    async def _open_new(self, exchange: _Exchange, name: str) -> list[Event]:
        params = build_session_params(self._launch.workdir, name, self._launch.settings.effort)
        result, events = await exchange.ask("session/new", params)
        exchange.translation.note_session(result)
        session_id = result.get("sessionId")
        self.session_id = session_id if isinstance(session_id, str) else None
        return events

    async def _load(self, exchange: _Exchange, name: str, session_id: str) -> list[Event]:
        """The events of loading the saved session ``session_id`` and moving it to the Kiro agent
        ``name``. Raises ResumeFailed when Kiro replays no history, as it makes an empty session
        for an id it has no saved conversation for."""
        params = {"sessionId": session_id, "cwd": self._launch.workdir, "mcpServers": []}
        result, loaded = await exchange.ask("session/load", params)
        if not exchange.translation.replayed:
            raise ResumeFailed(f"Kiro has no saved conversation {session_id}")
        exchange.translation.note_session(result)
        self.session_id = session_id
        _, moved = await exchange.ask("session/set_mode", {"sessionId": session_id, "modeId": name})
        return [*loaded, *moved]

    async def _prompt(self, exchange: _Exchange) -> AsyncIterator[Event]:
        """The events of prompting the session, ending with the turn's end. Cancelled, it leaves
        the prompt for Kiro to end, stopping it only once the cancel's grace has passed."""
        params = {
            "sessionId": self.session_id,
            "prompt": [{"type": "text", "text": self._launch.prompt}],
        }
        began = time.monotonic()
        prompting = exchange.send("session/prompt", params)
        self._prompt_sent = "sent"
        shielded = asyncio.shield(prompting)
        shielded.add_done_callback(_read_outcome)
        try:
            async for event in exchange.stream(shielded):
                yield event
        except asyncio.CancelledError:
            await self._cancel(exchange, prompting)
            raise
        finally:
            await cancel_and_wait(prompting)
        try:
            result = await prompting
        except AcpError as error:
            ending = exchange.translation.fail(error)
        else:
            elapsed = timedelta(seconds=time.monotonic() - began)
            ending = exchange.translation.finish(result, elapsed)
        for event in ending:
            yield exchange.own(event)

    async def _cancel(self, exchange: _Exchange, prompting: asyncio.Task[dict[str, Any]]) -> None:
        """Tell Kiro the session's prompt ``prompting`` is cancelled, and give it
        :data:`CANCEL_GRACE` to end it, however often this is cancelled meanwhile, taking in
        what Kiro reports of the turn while it ends."""
        await waited_out(self._wait_for_end(exchange, prompting))

    async def _wait_for_end(
        self, exchange: _Exchange, prompting: asyncio.Task[dict[str, Any]]
    ) -> None:
        session_id = self.session_id or ""
        ending = asyncio.ensure_future(
            exchange.connection.cancel(session_id, prompting, CANCEL_GRACE)
        )
        try:
            await exchange.take_in(ending)
            await ending
        finally:
            await cancel_and_wait(ending)

    def _effort_notes(self, translation: KiroAcpTranslation) -> list[Event]:
        use = EffortUse(
            self._launch.session_id,
            self._launch.agent.role,
            translation.model or DEFAULT_MODEL,
            self._launch.settings.effort,
            "ignores effort" if translation.ignores_effort else "takes effort",
        )
        return self._kiro.note_effort(use)
