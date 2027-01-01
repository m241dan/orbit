import asyncio
import contextlib
import json
import os
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from typing import Any, Self, get_args
from urllib.parse import quote

from orbit.agent.application.ports import (
    AgentLaunch,
    LaunchPlan,
    ProcessInput,
    ResumeFailed,
    RunningProcess,
    Spawner,
)
from orbit.agent.domain.agents import Agent, attribute_task
from orbit.agent.domain.claude_usage import (
    FRESH_TOTAL,
    NO_RUNNING_COUNT,
    Baseline,
    ClaudeSession,
    RunningCount,
    choose_baseline,
    choose_session,
    choose_turn_baseline,
    count_assistant_usage,
    find_next_session,
    find_reported_total,
    find_usage_since,
    is_unstarted_result,
    read_claude_total,
    read_own_usage,
    sum_running_count,
)
from orbit.agent.domain.inherited_env import build_agent_env
from orbit.agent.domain.runtimes import (
    Capabilities,
    Failure,
    RuntimeDescription,
    describe_missing_executable,
    starting_with,
)
from orbit.agent.domain.tools import FETCH_PAGE, name_orbit_tools, orbit_tool_grant
from orbit.agent.domain.usage_limits import claude_failure
from orbit.agent.external.cli_turns import (
    CliCommand,
    Crashed,
    RunnerWiring,
    crashed,
    followed,
    started,
)
from orbit.protocol import (
    AGENT_FAILED,
    AssistantMessage,
    Effort,
    ErrorOccurred,
    Event,
    ReasoningMessage,
    Settings,
    ToolCallFinished,
    ToolCallStarted,
    TurnEndReason,
    TurnFinished,
    TurnStarted,
    Usage,
    WorkspaceLevel,
)
from orbit.protocol.attachments import AttachmentKind
from orbit.tracing import AttributeKey, drop_unknown

STREAM_ARGS = ("-p", "--output-format", "stream-json", "--verbose")
MODEL_ID_PREFIX = "claude-"


@dataclass(frozen=True)
class ToolRules:
    allowed: tuple[str, ...]
    denied: tuple[str, ...]


READ_TOOLS = ("Read", "Glob", "Grep")
WEB_FETCH = "WebFetch"
WEB_TOOLS = ("WebSearch", WEB_FETCH)
WRITE_TOOLS = ("Edit", "Write", "NotebookEdit")
RUN_TOOLS = ("Bash", "PowerShell", "Monitor")
TODO_TOOLS = ("TodoWrite", "TaskCreate", "TaskGet", "TaskUpdate", "TaskList")
READ_ONLY_TOOLS = (*READ_TOOLS, *TODO_TOOLS)
LEVEL_TOOLS: dict[WorkspaceLevel, ToolRules] = {
    "none": ToolRules((), ()),
    "read": ToolRules(READ_TOOLS, WRITE_TOOLS),
    "write": ToolRules(READ_TOOLS + WRITE_TOOLS, RUN_TOOLS),
    "shell": ToolRules((), ()),
}
WEB_ALLOWED: dict[WorkspaceLevel, tuple[str, ...]] = {
    "none": WEB_TOOLS,
    "read": ("WebSearch",),
    "write": ("WebSearch",),
    "shell": (),
}
RESTRICTED_LEVELS: frozenset[WorkspaceLevel] = frozenset({"read", "write"})
LEVEL_ARGS: dict[WorkspaceLevel, tuple[str, ...]] = {
    "none": (),
    "read": (),
    "write": ("--permission-mode", "acceptEdits"),
    "shell": ("--permission-mode", "bypassPermissions"),
}
CAPABILITIES = Capabilities(
    resume=True,
    usage=True,
    max_turns=True,
    workspace_levels=frozenset(get_args(WorkspaceLevel)),
    web=True,
    effort=frozenset(get_args(Effort)),
    attachments=frozenset(get_args(AttachmentKind)),
)
RESULT_TIMING = {"num_turns": "turns", "duration_ms": "duration_ms"}
DESCRIPTION = RuntimeDescription("Claude", "claude")
MISSING_HINT = describe_missing_executable(DESCRIPTION)

TOKEN_VARIABLE = "ORBIT_AGENT_TOKEN"
SILENT_CALL_TIMEOUT = timedelta(minutes=30)
MILLISECOND = timedelta(milliseconds=1)
RECONNECT_WAITS = (5.0, 20.0)
LIVE_MCP_STATUSES = ("connected", "pending")


def orbit_tool_name(tool: str) -> str:
    return f"mcp__orbit__{tool}"


AGENT_RULES = (
    "You are an agent working for orbit, which hands out tasks and verifies the work. Talk to"
    f" orbit only through its MCP tools ({orbit_tool_name('*')})."
)


def replace_web_tools(tools: Sequence[str]) -> tuple[str, ...]:
    return (WEB_FETCH,) if FETCH_PAGE in tools else ()


def list_web_rules(settings: Settings, tools: Sequence[str]) -> ToolRules:
    if not settings.web:
        return ToolRules((), WEB_TOOLS)
    replaced = replace_web_tools(tools)
    allowed = WEB_ALLOWED[settings.workspace_level]
    return ToolRules(tuple(tool for tool in allowed if tool not in replaced), replaced)


def tool_rules(settings: Settings, tools: Sequence[str]) -> ToolRules:
    grant = orbit_tool_grant(tools)
    level = LEVEL_TOOLS[settings.workspace_level]
    web = list_web_rules(settings, tools)
    allowed = (*(orbit_tool_name(tool) for tool in grant.granted), *level.allowed, *web.allowed)
    denied = (*(orbit_tool_name(tool) for tool in grant.withheld), *level.denied, *web.denied)
    return ToolRules(allowed, denied)


def level_args(settings: Settings, tools: Sequence[str]) -> tuple[str, ...]:
    if settings.workspace_level == "none":
        return ("--tools", ",".join(list_web_rules(settings, tools).allowed))
    return LEVEL_ARGS[settings.workspace_level]


def agent_args(launch: AgentLaunch) -> list[str]:
    headers = {"Authorization": f"Bearer ${{{TOKEN_VARIABLE}}}"}
    server = {
        "type": "http",
        "url": launch.url,
        "headers": headers,
        "timeout": SILENT_CALL_TIMEOUT // MILLISECOND,
    }
    config = {"mcpServers": {"orbit": server}}
    tools = tool_rules(launch.settings, launch.tools)
    rules = f"{AGENT_RULES}\n\n{launch.instructions}"
    args = [*("--mcp-config", json.dumps(config), "--strict-mcp-config")]
    if launch.settings.workspace_level in RESTRICTED_LEVELS:
        tree_with_claude_md = os.path.abspath(launch.workdir)
        folders = (tree_with_claude_md, *launch.place.folders)
        args += ["--restricted", *(arg for folder in folders for arg in ("--add-dir", folder))]
    args += ["--disallowedTools", ",".join(tools.denied)]
    return [*args, "--allowedTools", ",".join(tools.allowed), "--append-system-prompt", rules]


SETTINGS_FILE = ".claude/settings.json"


def build_claude_home_files() -> dict[str, str]:
    return {SETTINGS_FILE: json.dumps({}) + "\n"}


def agent_env(agent: Agent, telemetry: Mapping[str, str]) -> dict[str, str]:
    return build_agent_env(_build_own_env(agent, telemetry))


def _build_own_env(agent: Agent, telemetry: Mapping[str, str]) -> dict[str, str]:
    return {
        TOKEN_VARIABLE: agent.token,
        "ENABLE_TOOL_SEARCH": "false",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD": "1",
        "MCP_TOOL_TIMEOUT": str(SILENT_CALL_TIMEOUT // MILLISECOND),
        **telemetry,
    }


def agent_telemetry_env(
    endpoint: str | None, protocol: str, resource: Mapping[str, str], trace: Mapping[str, str]
) -> dict[str, str]:
    if endpoint is None:
        return {}
    percent_encoded_attributes = ",".join(
        f"{key}={quote(value, safe='')}" for key, value in resource.items()
    )
    return {
        "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
        "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA": "1",
        "OTEL_METRICS_EXPORTER": "otlp",
        "OTEL_LOGS_EXPORTER": "otlp",
        "OTEL_TRACES_EXPORTER": "otlp",
        "OTEL_EXPORTER_OTLP_PROTOCOL": protocol,
        "OTEL_EXPORTER_OTLP_ENDPOINT": endpoint,
        "OTEL_RESOURCE_ATTRIBUTES": percent_encoded_attributes,
        **trace,
    }


def carry_trace_context(launch: AgentLaunch) -> dict[str, str]:
    context = {"TRACEPARENT": launch.traceparent, "TRACESTATE": launch.tracestate}
    return drop_unknown(context)


def describe_agent_resource(launch: AgentLaunch) -> dict[str, str]:
    agent = launch.agent
    task_id = attribute_task(agent.task_id)
    task = {} if task_id is None else {AttributeKey.TASK_ID: task_id}
    return {
        **task,
        AttributeKey.AGENT_ID: agent.id,
        AttributeKey.ROLE: agent.role,
        AttributeKey.WORKSPACE_ID: launch.workspace_id,
    }


class OrbitUnreached(RuntimeError):
    """Raised when the agent started without reaching orbit's MCP server, before any work."""


def check_orbit_connected(message: dict[str, Any]) -> None:
    servers = {server["name"]: server["status"] for server in message.get("mcp_servers", [])}
    status = servers.get("orbit")
    if status not in LIVE_MCP_STATUSES:
        raise OrbitUnreached(f"The agent couldn't reach orbit's MCP server (status: {status}).")


def translate(
    turn_id: str, message: dict[str, Any], baseline: Baseline = FRESH_TOTAL
) -> list[Event]:
    """Map one stream-json message to protocol events, a result's usage counted since the
    session's ``baseline``. Raises :class:`RuntimeError` when a known message lacks what it
    should hold."""
    if is_unstarted_result(message):
        return []
    try:
        return _events(turn_id, message, baseline)
    except KeyError, TypeError:
        raise RuntimeError(f"Unexpected output from claude: {json.dumps(message)[:200]}") from None


def _events(turn_id: str, message: dict[str, Any], baseline: Baseline) -> list[Event]:
    match message.get("type"):
        case "assistant":
            return _assistant_events(turn_id, message["message"]["content"])
        case "user":
            return _tool_result_events(turn_id, message["message"]["content"])
        case "result":
            return _result_events(turn_id, message, baseline)
        case _:
            return []


def _assistant_events(turn_id: str, blocks: list[dict[str, Any]]) -> list[Event]:
    return [event for block in blocks if (event := _translate_block(turn_id, block)) is not None]


def _translate_block(turn_id: str, block: dict[str, Any]) -> Event | None:
    match block["type"]:
        case "text" | "thinking":
            return _said(turn_id, block)
        case "tool_use":
            return ToolCallStarted(
                turn_id=turn_id,
                call_id=block["id"],
                name=block["name"],
                arguments=block["input"],
            )
        case _:
            return None


def _said(turn_id: str, block: dict[str, Any]) -> Event | None:
    if block["type"] == "text":
        return AssistantMessage(turn_id=turn_id, text=block["text"]) if block["text"] else None
    thinking = block["thinking"]
    return ReasoningMessage(turn_id=turn_id, text=thinking) if thinking.strip() else None


def _tool_result_events(turn_id: str, content: str | list[dict[str, Any]]) -> list[Event]:
    if isinstance(content, str):
        return []
    return [
        ToolCallFinished(
            turn_id=turn_id,
            call_id=block["tool_use_id"],
            output=_tool_output(block["content"]),
            is_error=block.get("is_error", False),
        )
        for block in content
        if block["type"] == "tool_result"
    ]


def _tool_output(content: str | list[dict[str, Any]]) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(part["text"] for part in content if part["type"] == "text")


def _result_events(turn_id: str, message: dict[str, Any], baseline: Baseline) -> list[Event]:
    usage = _count_turn_usage(message, baseline)
    if message.get("subtype") == "error_max_turns":
        return [TurnFinished(turn_id=turn_id, reason="max_steps", usage=usage)]
    if message.get("is_error"):
        return [
            ErrorOccurred(
                turn_id=turn_id,
                code=AGENT_FAILED,
                message=message.get("result") or message["subtype"],
            ),
            TurnFinished(turn_id=turn_id, reason="error", usage=usage),
        ]
    return [TurnFinished(turn_id=turn_id, reason="completed", usage=usage)]


def _count_turn_usage(message: dict[str, Any], baseline: Baseline) -> Usage | None:
    timing = _read_timing(message)
    total = read_claude_total(message)
    if total is None:
        return Usage(**timing) if timing else None
    spent = find_usage_since(total, baseline, read_own_usage(message))
    return Usage(**(spent.model_dump() | timing))


def _read_timing(message: dict[str, Any]) -> dict[str, Any]:
    return {
        field: message[key] for key, field in RESULT_TIMING.items() if message.get(key) is not None
    }


def _find_stdin(process: RunningProcess) -> ProcessInput:
    assert process.stdin
    return process.stdin


async def _send(stdin: ProcessInput, prompt: str) -> None:
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        stdin.write(prompt.encode())
        await stdin.drain()
    stdin.close()


class ClaudeCliRunner:
    capabilities = CAPABILITIES
    orbit_tools = name_orbit_tools(orbit_tool_name)
    read_only_tools = READ_ONLY_TOOLS
    full_model_ids = starting_with(MODEL_ID_PREFIX)
    description = DESCRIPTION

    def __init__(
        self,
        command: Sequence[str] = (DESCRIPTION.executable,),
        *,
        endpoint: str | None = None,
        protocol: str = "http/protobuf",
        spawner: Spawner,
        reconnect_waits: tuple[float, ...] = RECONNECT_WAITS,
    ) -> None:
        self._session_by_agent: dict[str, ClaudeSession] = {}
        self._command = tuple(command)
        self._spawner = spawner
        self._reconnect_waits = reconnect_waits
        self._endpoint = endpoint
        self._protocol = protocol

    @classmethod
    def build(cls, wiring: RunnerWiring) -> Self:
        return cls(endpoint=wiring.endpoint, protocol=wiring.protocol, spawner=wiring.spawner)

    def conversation(self, agent_id: str) -> str | None:
        session = self._session_by_agent.get(agent_id)
        return None if session is None else session.session_id

    def set_conversation(self, agent_id: str, handle: str | None) -> None:
        self._replace_session(
            agent_id, choose_session(self._session_by_agent.get(agent_id), handle)
        )

    def _replace_session(self, agent_id: str, session: ClaudeSession | None) -> None:
        if session is None:
            self._session_by_agent.pop(agent_id, None)
        else:
            self._session_by_agent[agent_id] = session

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        """The agent's run, remembering the Claude session it reports for :meth:`resume_agent`."""
        self._replace_session(launch.agent.id, None)
        async for event in self._carry_on(launch.agent.id, launch, None):
            yield event

    async def resume_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        """The agent's run carried on from the Claude session its last turn reported. Raises
        :class:`ResumeFailed` when there's none, or the CLI exits before reporting it."""
        agent_id = launch.agent.id
        resume = self.conversation(agent_id)
        if resume is None:
            raise ResumeFailed(f"{agent_id} has no Claude session to resume")
        async for event in self._carry_on(agent_id, launch, resume):
            yield event

    async def converse(self, turn_id: str, launch: AgentLaunch) -> AsyncIterator[Event]:
        """A turn of the agent's conversation, resuming its Claude session after the first. Raises
        :class:`ResumeFailed` when a resuming turn's CLI exits before reporting its session."""
        async for event in self._carry_on(turn_id, launch, self.conversation(launch.agent.id)):
            yield event

    async def _carry_on(
        self, turn_id: str, launch: AgentLaunch, resume: str | None
    ) -> AsyncIterator[Event]:
        agent_id = launch.agent.id
        baseline = choose_baseline(self._session_by_agent.get(agent_id))
        turn = self._turn(launch, resume, baseline)
        try:
            async for event in turn.run(turn_id):
                yield event
        except Crashed as exc:
            if resume and not turn.session_id:
                raise ResumeFailed(str(exc)) from exc
            raise
        finally:
            current = self._session_by_agent.get(agent_id)
            next_session = find_next_session(current, turn.session_id, turn.reported_total)
            self._replace_session(agent_id, next_session)

    def failure(self, message: str) -> Failure | None:
        return claude_failure(message)

    def _turn(self, launch: AgentLaunch, resume: str | None, baseline: Baseline) -> _Turn:
        args = [*self._command, *STREAM_ARGS]
        if launch.settings.model:
            args += ["--model", launch.settings.model]
        if launch.settings.effort:
            args += ["--effort", launch.settings.effort]
        args += level_args(launch.settings, launch.tools)
        if resume:
            args += ["--resume", resume]
        args += agent_args(launch)
        command = CliCommand(
            tuple(args),
            self.env(launch),
            launch.cwd,
            MISSING_HINT,
            place=launch.place,
            process_tag=launch.process_tag,
        )
        turn = _Turn(self._spawner, command, launch.prompt, launch.agent.id, baseline)
        turn.reconnect_waits = self._reconnect_waits
        return turn

    def env(self, launch: AgentLaunch) -> dict[str, str]:
        telemetry = agent_telemetry_env(
            self._endpoint,
            self._protocol,
            describe_agent_resource(launch),
            carry_trace_context(launch),
        )
        return agent_env(launch.agent, telemetry)

    def build_home_files(self, launch: LaunchPlan) -> dict[str, str]:
        return build_claude_home_files()


class _Turn:
    def __init__(
        self,
        spawner: Spawner,
        command: CliCommand,
        prompt: str,
        agent_id: str,
        start_baseline: Baseline,
    ):
        self._spawner = spawner
        self._command = command
        self._prompt = prompt
        self._agent_id = agent_id
        self.reconnect_waits: tuple[float, ...] = ()
        self.session_id: str | None = None
        self._start_baseline = start_baseline
        self.reported_total: Usage | None = None
        self._running_count: RunningCount = NO_RUNNING_COUNT

    async def run(self, turn_id: str) -> AsyncIterator[Event]:
        async for event in self._run(turn_id):
            yield event.model_copy(update={"agent_id": self._agent_id})

    async def _run(self, turn_id: str) -> AsyncIterator[Event]:
        """The turn's events; stopped or failing before a result, the turn is finished first with
        what its assistant messages reported since the last result, if they reported any."""
        yield TurnStarted(turn_id=turn_id)
        try:
            async for event in self._launch_reaching_orbit(turn_id):
                yield event
        except asyncio.CancelledError:
            for event in self._finish_uncounted(turn_id, "cancelled"):
                yield event
            raise
        except Exception:
            for event in self._finish_uncounted(turn_id, "error"):
                yield event
            raise

    def _finish_uncounted(self, turn_id: str, reason: TurnEndReason) -> list[Event]:
        usage = sum_running_count(self._running_count)
        return [] if usage is None else [TurnFinished(turn_id=turn_id, reason=reason, usage=usage)]

    async def _launch_reaching_orbit(self, turn_id: str) -> AsyncIterator[Event]:
        waits = iter(self.reconnect_waits)
        while True:
            try:
                async for event in self._launch(turn_id):
                    yield event
                return
            except OrbitUnreached:
                wait = next(waits, None)
                if wait is None:
                    raise
                await asyncio.sleep(wait)

    async def _launch(self, turn_id: str) -> AsyncIterator[Event]:
        async with contextlib.AsyncExitStack() as stack:
            process = await started(stack, self._spawner, self._command, asyncio.subprocess.PIPE)
            converse = partial(self._converse, turn_id, _find_stdin(process))
            async for event in followed(
                process, converse, partial(crashed, DESCRIPTION.executable)
            ):
                yield event

    async def _converse(
        self, turn_id: str, stdin: ProcessInput, stdout: asyncio.StreamReader
    ) -> AsyncIterator[Event]:
        await _send(stdin, self._prompt)
        async for event in self._read_events(turn_id, stdout):
            yield event

    async def _read_events(
        self, turn_id: str, stdout: asyncio.StreamReader
    ) -> AsyncIterator[Event]:
        async for raw in stdout:
            line = raw.decode(errors="replace").strip()
            if line:
                for event in self._translate(turn_id, self._parse(line)):
                    yield event

    def _translate(self, turn_id: str, message: dict[str, Any]) -> list[Event]:
        baseline = choose_turn_baseline(self._start_baseline, self.reported_total)
        events = translate(turn_id, message, baseline)
        self.reported_total = find_reported_total(message, self.reported_total)
        self._running_count = (
            NO_RUNNING_COUNT
            if any(isinstance(event, TurnFinished) for event in events)
            else count_assistant_usage(self._running_count, message)
        )
        return events

    def _parse(self, line: str) -> dict[str, Any]:
        try:
            message: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError:
            raise RuntimeError(f"Unexpected output from claude: {line[:200]}") from None
        if (session_id := message.get("session_id")) and not is_unstarted_result(message):
            self.session_id = session_id
        if message.get("subtype") == "init":
            check_orbit_connected(message)
        return message
