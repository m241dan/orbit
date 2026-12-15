"""Agent launcher backed by the Claude Code CLI (``claude -p``).

Each turn spawns ``claude -p --output-format stream-json --verbose`` with the
prompt on stdin and translates its JSON-lines output into protocol events.
Later turns of a conversation pass ``--resume <session_id>`` so Claude keeps it.

Agents are runs of the CLI connected to orbit's MCP server, told to fetch their task
from it. Their token travels in the environment, so other users can't read it from the
process list. Their effort is orbit's setting, or the CLI's default, never orbit's own
environment's. Given a collector, agents send the CLI's own metrics, logs and traces to it,
labelled with who they are, its spans under their process's, but never with orbit's headers or
the content of their prompts and tools.
"""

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
    ContainerPlace,
    HostPlace,
    Place,
    ProcessInput,
    ResumeFailed,
    RunningProcess,
    Spawner,
)
from orbit.agent.domain.agents import Agent, attribute_task
from orbit.agent.domain.inherited_env import (
    InheritedVariables,
    build_agent_env,
    inherit_variables,
)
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
    OTLP_HEADER_VARIABLES,
    CliCommand,
    Conversations,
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
    TurnFinished,
    TurnStarted,
    Usage,
    WorkspaceLevel,
)
from orbit.protocol.attachments import AttachmentKind
from orbit.tracing import AttributeKey, drop_unknown

STREAM_ARGS = ("-p", "--output-format", "stream-json", "--verbose")
# What a full model id starts with, such as claude-sonnet-5-5; the aliases are the package's.
MODEL_ID_PREFIX = "claude-"


@dataclass(frozen=True)
class ToolRules:
    """The tools an agent may use, and those it's denied, by the names agents see them by."""

    allowed: tuple[str, ...]
    denied: tuple[str, ...]


READ_TOOLS = ("Read", "Glob", "Grep")
"""What an agent at the workspace level ``read`` may use besides orbit's tools: reading and
searching its tree, never running code or writing files."""
WEB_FETCH = "WebFetch"
"""The tool that fetches pages, which ``fetch_page`` replaces while habitats are enabled."""
WEB_TOOLS = ("WebSearch", WEB_FETCH)
"""The tools that reach the web, which an agent without web access is denied at every level."""
WRITE_TOOLS = ("Edit", "Write", "NotebookEdit")
"""The tools that write files: denied at the workspace level ``read``, allowed at ``write``."""
RUN_TOOLS = ("Bash", "PowerShell", "Monitor")
"""The tools that run commands, denied at the workspace level ``write``; ``--restricted``
removes them too, as its ``--help`` says, Bash, PowerShell and the other code-running tools."""
LEVEL_TOOLS: dict[WorkspaceLevel, ToolRules] = {
    "none": ToolRules((), ()),
    "read": ToolRules(READ_TOOLS, WRITE_TOOLS),
    "write": ToolRules(READ_TOOLS + WRITE_TOOLS, RUN_TOOLS),
    "shell": ToolRules((), ()),
}
"""The built-in tools an agent at each workspace level may use, and those it's denied, besides
the web's; at ``none`` it has none to use, and at ``shell`` every one is approved."""
WEB_ALLOWED: dict[WorkspaceLevel, tuple[str, ...]] = {
    "none": WEB_TOOLS,
    # Restricting the CLI disables WebFetch unless the built-in tool set is replaced to name it.
    "read": ("WebSearch",),
    "write": ("WebSearch",),
    "shell": (),
}
"""The web tools an agent with web access at each workspace level is allowed by name."""
RESTRICTED_LEVELS: frozenset[WorkspaceLevel] = frozenset({"read", "write"})
"""The workspace levels whose agents run the CLI restricted, so they can't run code."""
LEVEL_ARGS: dict[WorkspaceLevel, tuple[str, ...]] = {
    "none": (),
    "read": (),
    "write": ("--permission-mode", "acceptEdits"),
    "shell": ("--permission-mode", "bypassPermissions"),
}
"""The flags giving an agent each workspace level, besides the tools it may use."""
# The CLI resumes sessions, reports usage, caps turns, takes every workspace level, web access
# and effort, and reads text, PDFs and images.
CAPABILITIES = Capabilities(
    resume=True,
    usage=True,
    max_turns=True,
    workspace_levels=frozenset(get_args(WorkspaceLevel)),
    web=True,
    effort=frozenset(get_args(Effort)),
    attachments=frozenset(get_args(AttachmentKind)),
)
# What a ``result`` message reports about the turn's cost: token counts under ``usage``, and
# totals named differently from Usage's fields.
TOKEN_KINDS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)
USAGE_TOTALS = {"total_cost_usd": "cost_usd", "num_turns": "turns", "duration_ms": "duration_ms"}
DESCRIPTION = RuntimeDescription("Claude", "claude", "Install Claude Code")
"""What Claude Code is, the same for every launch: its CLI, ``claude``, of any version."""
MISSING_HINT = describe_missing_executable(DESCRIPTION)

# How agents reach orbit, and what they're told about it.
TOKEN_VARIABLE = "ORBIT_AGENT_TOKEN"
# complete_task waits for verification, which can take minutes. Claude Code reads it, in
# milliseconds, from MCP_TOOL_TIMEOUT and from the server's "timeout" in --mcp-config; without the
# latter it aborts a call that sends nothing for five minutes.
TOOL_TIMEOUT = timedelta(minutes=30)
MILLISECOND = timedelta(milliseconds=1)
# Statuses the CLI reports for an MCP server that is, or is about to be, usable.
LIVE_MCP_STATUSES = ("connected", "pending")
# The variable setting the CLI's effort, which would otherwise override orbit's setting, or the
# CLI's default when orbit has none.
EFFORT_VARIABLE = "CLAUDE_CODE_EFFORT_LEVEL"
# The variables having the CLI put prompts, tools' inputs and outputs, whole API bodies or model
# output in its telemetry, past orbit's redaction (the agent-analysis telemetry plan's decision
# 19), with the detailed beta tracing's endpoint, which would send logs and traces elsewhere than
# orbit's collector; and the trace context of whatever started orbit, which isn't the parent of
# an agent's spans.
UNSENT_VARIABLES = (
    "OTEL_LOG_USER_PROMPTS",
    "OTEL_LOG_TOOL_DETAILS",
    "OTEL_LOG_TOOL_CONTENT",
    "OTEL_LOG_RAW_API_BODIES",
    "ENABLE_BETA_TRACING_DETAILED",
    "BETA_TRACING_ENDPOINT",
    "TRACEPARENT",
    "TRACESTATE",
)
# Orbit's variables an agent doesn't inherit: its effort level, the OTLP headers, the variables
# putting content in its telemetry and a trace context, whatever the exporter.
DROPPED_VARIABLES = frozenset({EFFORT_VARIABLE, *OTLP_HEADER_VARIABLES, *UNSENT_VARIABLES})


def orbit_tool_name(tool: str) -> str:
    """The name an agent sees orbit's ``tool`` by."""
    return f"mcp__orbit__{tool}"


# How agents are told to work is in the replies to their calls, which know their role.
AGENT_RULES = (
    "You are an agent working for orbit, which hands out tasks and verifies the work. Talk to"
    f" orbit only through its MCP tools ({orbit_tool_name('*')})."
)


def replace_web_tools(tools: Sequence[str]) -> tuple[str, ...]:
    """The web tools an agent granted orbit's ``tools`` goes without, as orbit's replace them:
    ``WebFetch`` when it's granted ``fetch_page``, as it is while habitats are enabled."""
    return (WEB_FETCH,) if FETCH_PAGE in tools else ()


def list_web_rules(settings: Settings, tools: Sequence[str]) -> ToolRules:
    """The web tools an agent with ``settings``, granted orbit's ``tools``, is allowed by name,
    as its workspace level says, and denied: with web access, those orbit's replace, and
    without it, every one."""
    if not settings.web:
        return ToolRules((), WEB_TOOLS)
    replaced = replace_web_tools(tools)
    allowed = WEB_ALLOWED[settings.workspace_level]
    return ToolRules(tuple(tool for tool in allowed if tool not in replaced), replaced)


def tool_rules(settings: Settings, tools: Sequence[str]) -> ToolRules:
    """The tools an agent with ``settings`` may use: orbit's ``tools``, those its workspace
    level allows, and the web's it's allowed by name; and those it's denied: orbit's others,
    those its workspace level denies, and the web's it's denied, as :func:`list_web_rules`
    says."""
    grant = orbit_tool_grant(tools)
    level = LEVEL_TOOLS[settings.workspace_level]
    web = list_web_rules(settings, tools)
    allowed = (*(orbit_tool_name(tool) for tool in grant.granted), *level.allowed, *web.allowed)
    denied = (*(orbit_tool_name(tool) for tool in grant.withheld), *level.denied, *web.denied)
    return ToolRules(allowed, denied)


def level_args(settings: Settings, tools: Sequence[str]) -> tuple[str, ...]:
    """The flags giving an agent with ``settings``, granted orbit's ``tools``, its workspace
    level: at ``none``, only the web's tools it's allowed, as :func:`list_web_rules` says."""
    if settings.workspace_level == "none":
        return ("--tools", ",".join(list_web_rules(settings, tools).allowed))
    return LEVEL_ARGS[settings.workspace_level]


def agent_args(launch: AgentLaunch) -> list[str]:
    """Flags connecting a CLI to orbit's MCP server, and only to it, allowing the role's tools
    (and hiding orbit's others) and telling it the rules and its role. An agent at the
    workspace level ``read`` or ``write`` can read and search its tree, and at ``write`` edit
    it, but run nothing."""
    headers = {"Authorization": f"Bearer ${{{TOKEN_VARIABLE}}}"}
    server = {
        "type": "http",
        "url": launch.url,
        "headers": headers,
        "timeout": TOOL_TIMEOUT // MILLISECOND,
    }
    config = {"mcpServers": {"orbit": server}}
    tools = tool_rules(launch.settings, launch.tools)
    rules = f"{AGENT_RULES}\n\n{launch.instructions}"
    args = [*("--mcp-config", json.dumps(config), "--strict-mcp-config")]
    if launch.settings.workspace_level in RESTRICTED_LEVELS:
        # --restricted removes Bash and its kin, so the agent can't run code.
        # --restricted skips CLAUDE.md discovery; naming the tree (with the variable agent_env
        # adds to the agent's environment) brings the project's CLAUDE.md back.
        args += ["--restricted", "--add-dir", os.path.abspath(launch.workdir)]
    # Never empty: a grant of every orbit tool includes fetch_page, which replaces WebFetch.
    args += ["--disallowedTools", ",".join(tools.denied)]
    return [*args, "--allowedTools", ",".join(tools.allowed), "--append-system-prompt", rules]


SETTINGS_FILE = ".claude/settings.json"
"""Where in a home Claude Code reads its user settings."""


def build_claude_home_files() -> dict[str, str]:
    """The home files of a container a Claude Code agent runs in: its user settings, empty, so
    no hook or setting of orbit's user comes along; orbit gives the agent everything else
    through its flags and environment, on the host as in a container, and writes no settings
    there."""
    return {SETTINGS_FILE: json.dumps({}) + "\n"}


_HOST = HostPlace()


def agent_env(agent: Agent, telemetry: Mapping[str, str], place: Place = _HOST) -> dict[str, str]:
    """The environment ``agent``'s CLI runs in, in ``place``: the agent's token and the
    variables orbit sets for it, the ``telemetry`` ones among them, if any; on the host, beside
    orbit's own environment, without its effort level, OTLP headers, content opt-ins and trace
    context; in a container, with nothing of orbit's, as :func:`build_agent_env` says."""
    own = _build_own_env(agent, telemetry)
    if isinstance(place, ContainerPlace):
        return build_agent_env(own)
    inherited = inherit_variables(os.environ, InheritedVariables.EVERY_VARIABLE, DROPPED_VARIABLES)
    return {**inherited, **own}


def _build_own_env(agent: Agent, telemetry: Mapping[str, str]) -> dict[str, str]:
    """The variables orbit sets for ``agent``'s CLI: its token, those loading orbit's tools up
    front and keeping its context to its task, the tool timeout, and the ``telemetry``
    ones."""
    return {
        TOKEN_VARIABLE: agent.token,
        "ENABLE_TOOL_SEARCH": "false",  # Load orbit's tools up front, not on first use.
        # The user's auto-memory is about their own sessions; an agent's context is its task.
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD": "1",
        "MCP_TOOL_TIMEOUT": str(TOOL_TIMEOUT // MILLISECOND),
        **telemetry,
    }


def agent_telemetry_env(
    endpoint: str | None, protocol: str, resource: Mapping[str, str], trace: Mapping[str, str]
) -> dict[str, str]:
    """The variables having an agent's CLI send its metrics, logs and traces to the OTLP
    collector at ``endpoint``, its base URL, over ``protocol`` (``http/protobuf`` or ``grpc``),
    described by the attributes ``resource``, its spans under the trace context ``trace``'s
    variables give; none without an endpoint."""
    if endpoint is None:
        return {}
    # OpenTelemetry's spec has the values percent-encoded, so commas and equals signs in them
    # don't split the list.
    attributes = ",".join(f"{key}={quote(value, safe='')}" for key, value in resource.items())
    return {
        "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
        "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA": "1",  # The CLI's spans, still a beta.
        "OTEL_METRICS_EXPORTER": "otlp",
        "OTEL_LOGS_EXPORTER": "otlp",
        "OTEL_TRACES_EXPORTER": "otlp",
        "OTEL_EXPORTER_OTLP_PROTOCOL": protocol,
        "OTEL_EXPORTER_OTLP_ENDPOINT": endpoint,
        "OTEL_RESOURCE_ATTRIBUTES": attributes,
        **trace,
    }


def carry_trace_context(launch: AgentLaunch) -> dict[str, str]:
    """The variables giving ``launch``'s agent the W3C trace context it carries, those of it
    it has."""
    context = {"TRACEPARENT": launch.traceparent, "TRACESTATE": launch.tracestate}
    return drop_unknown(context)


def describe_agent_resource(launch: AgentLaunch) -> dict[str, str]:
    """The attributes describing ``launch``'s agent in its telemetry: its task's id, unless it's
    the planner, which has none, its own id, its role and its workspace's id."""
    agent = launch.agent
    task_id = attribute_task(agent.task_id)
    task = {} if task_id is None else {AttributeKey.TASK_ID: task_id}
    return {
        **task,
        AttributeKey.AGENT_ID: agent.id,
        AttributeKey.ROLE: agent.role,
        AttributeKey.WORKSPACE_ID: launch.workspace_id,
    }


def check_orbit_connected(message: dict[str, Any]) -> None:
    """Raise unless the CLI's ``init`` message shows orbit's MCP server connecting."""
    servers = {server["name"]: server["status"] for server in message.get("mcp_servers", [])}
    status = servers.get("orbit")
    if status not in LIVE_MCP_STATUSES:
        raise RuntimeError(f"The agent couldn't reach orbit's MCP server (status: {status}).")


def is_unstarted_result(message: dict[str, Any]) -> bool:
    """Whether ``message`` is the result of a turn the CLI never started, as when the conversation
    it was to resume is gone: an error after no turns that gives no reason, Claude Code saying why
    on its stderr instead."""
    return (
        message.get("type") == "result"
        and bool(message.get("is_error"))
        and message.get("num_turns") == 0
        and not message.get("result")
    )


def translate(turn_id: str, message: dict[str, Any]) -> list[Event]:
    """Map one stream-json message to protocol events. Unknown messages map to none, as does the
    result of a turn the CLI never started, which leaves the CLI to exit without finishing the
    turn, its stderr saying why; a known one missing what it should hold raises RuntimeError."""
    if is_unstarted_result(message):
        return []
    try:
        return _events(turn_id, message)
    except KeyError, TypeError:
        raise RuntimeError(f"Unexpected output from claude: {json.dumps(message)[:200]}") from None


def _events(turn_id: str, message: dict[str, Any]) -> list[Event]:
    match message.get("type"):
        case "assistant":
            return _assistant_events(turn_id, message["message"]["content"])
        case "user":
            return _tool_result_events(turn_id, message["message"]["content"])
        case "result":
            return _result_events(turn_id, message)
        case _:
            return []


def _assistant_events(turn_id: str, blocks: list[dict[str, Any]]) -> list[Event]:
    return [event for block in blocks if (event := _translate_block(turn_id, block)) is not None]


def _translate_block(turn_id: str, block: dict[str, Any]) -> Event | None:
    """The event an assistant content ``block`` makes, if any: text is a message, thinking is
    reasoning, and a tool use starts a call; empty text or thinking, and other blocks, make none."""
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
    """The message a text ``block`` makes, or the reasoning a thinking one does, if it isn't
    empty."""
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


def _result_events(turn_id: str, message: dict[str, Any]) -> list[Event]:
    usage = _usage(message)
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


def _usage(message: dict[str, Any]) -> Usage | None:
    """What the turn a ``result`` message ends cost, if it says anything about that."""
    tokens = message.get("usage") or {}
    fields = {**_known(message, USAGE_TOTALS), **_known(tokens, TOKEN_KINDS)}
    return Usage(**fields) if fields else None


def _known(values: dict[str, Any], names: Mapping[str, str] | tuple[str, ...]) -> dict[str, Any]:
    """The ``values`` given under ``names``' keys, keyed by the Usage fields they name (a tuple
    names fields of the same name)."""
    fields = names if isinstance(names, Mapping) else {name: name for name in names}
    return {field: values[key] for key, field in fields.items() if values.get(key) is not None}


def _stdin(process: RunningProcess) -> ProcessInput:
    """The process's stdin; it was started with it piped."""
    assert process.stdin
    return process.stdin


async def _send(stdin: ProcessInput, prompt: str) -> None:
    """Write ``prompt`` to the CLI and close its stdin."""
    # A CLI that exits before reading its prompt (rejecting its flags, say) breaks the pipe;
    # what it printed says why, so the turn reads that rather than failing here.
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        stdin.write(prompt.encode())
        await stdin.drain()
    stdin.close()


class ClaudeCliRunner(Conversations):
    """Runs agents as Claude CLI sessions connected to orbit, run as ``command`` and started by
    ``spawner``, which send their telemetry to the OTLP collector at ``endpoint`` over
    ``protocol``, if given. Its full model ids are those ``full_model_ids`` takes, starting with
    ``MODEL_ID_PREFIX``, and ``description`` says what it is."""

    capabilities = CAPABILITIES
    orbit_tools = name_orbit_tools(orbit_tool_name)
    full_model_ids = starting_with(MODEL_ID_PREFIX)
    description = DESCRIPTION

    def __init__(
        self,
        command: Sequence[str] = (DESCRIPTION.executable,),
        *,
        endpoint: str | None = None,
        protocol: str = "http/protobuf",
        spawner: Spawner,
    ) -> None:
        super().__init__()
        self._command = tuple(command)
        self._spawner = spawner
        self._endpoint = endpoint
        self._protocol = protocol

    @classmethod
    def build(cls, wiring: RunnerWiring) -> Self:
        """A runner whose agents start through the spawner ``wiring`` gives and send their
        telemetry to the collector it gives."""
        return cls(endpoint=wiring.endpoint, protocol=wiring.protocol, spawner=wiring.spawner)

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        """Run the agent as a new Claude session connected to orbit, as ``launch`` says."""
        async for event in self._turn(launch, None).run(launch.agent.id):
            yield event

    async def converse(self, turn_id: str, launch: AgentLaunch) -> AsyncIterator[Event]:
        """A turn of the agent's conversation: its first starts a Claude session, later ones
        resume it, each agent's apart from the others'. A resuming turn whose CLI exits before
        reporting its session raises ResumeFailed."""
        agent_id = launch.agent.id
        resume = self.conversation(agent_id)
        turn = self._turn(launch, resume)
        try:
            async for event in turn.run(turn_id):
                yield event
        except Crashed as exc:
            if resume and not turn.session_id:
                raise ResumeFailed(str(exc)) from exc
            raise
        finally:
            self.remember(agent_id, turn.session_id)

    def failure(self, message: str) -> Failure | None:
        """The failure Claude Code's error ``message`` tells, as :func:`claude_failure` says."""
        return claude_failure(message)

    def _turn(self, launch: AgentLaunch, resume: str | None) -> _Turn:
        """A turn of ``launch``'s agent, resuming the Claude session ``resume`` if given."""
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
        return _Turn(self._spawner, command, launch.prompt, launch.agent.id)

    def env(self, launch: AgentLaunch) -> dict[str, str]:
        """The environment ``launch``'s agent runs in."""
        telemetry = agent_telemetry_env(
            self._endpoint,
            self._protocol,
            describe_agent_resource(launch),
            carry_trace_context(launch),
        )
        return agent_env(launch.agent, telemetry, launch.place)

    def build_home_files(self, launch: AgentLaunch) -> dict[str, str]:
        """The home files of the container ``launch``'s agent runs in, as
        :func:`build_claude_home_files` says."""
        return build_claude_home_files()


class _Turn:
    """One run of the CLI as ``command``, started by ``spawner``: sends it ``prompt`` and
    translates what it says, noting the id of the Claude session it ran in."""

    def __init__(self, spawner: Spawner, command: CliCommand, prompt: str, agent_id: str):
        self._spawner = spawner
        self._command = command
        self._prompt = prompt
        self._agent_id = agent_id
        self.session_id: str | None = None

    async def run(self, turn_id: str) -> AsyncIterator[Event]:
        async for event in self._run(turn_id):
            yield event.model_copy(update={"agent_id": self._agent_id})

    async def _run(self, turn_id: str) -> AsyncIterator[Event]:
        yield TurnStarted(turn_id=turn_id)
        # Cancelled, or the CLI failed: leaving the stack stops it and whatever it started.
        async with contextlib.AsyncExitStack() as stack:
            process = await started(stack, self._spawner, self._command, asyncio.subprocess.PIPE)
            converse = partial(self._converse, turn_id, _stdin(process))
            async for event in followed(
                process, converse, partial(crashed, DESCRIPTION.executable)
            ):
                yield event

    async def _converse(
        self, turn_id: str, stdin: ProcessInput, stdout: asyncio.StreamReader
    ) -> AsyncIterator[Event]:
        """Send the prompt on ``stdin``, then translate what the CLI prints on ``stdout``."""
        await _send(stdin, self._prompt)
        async for event in self._read_events(turn_id, stdout):
            yield event

    async def _read_events(
        self, turn_id: str, stdout: asyncio.StreamReader
    ) -> AsyncIterator[Event]:
        async for raw in stdout:
            line = raw.decode(errors="replace").strip()
            if line:
                for event in translate(turn_id, self._parse(line)):
                    yield event

    def _parse(self, line: str) -> dict[str, Any]:
        try:
            message: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError:
            raise RuntimeError(f"Unexpected output from claude: {line[:200]}") from None
        # A turn the CLI never started didn't run in the session it names, the one it was asked
        # to resume, so a resuming turn fails to resume rather than seeming to carry it on.
        if (session_id := message.get("session_id")) and not is_unstarted_result(message):
            self.session_id = session_id
        if message.get("subtype") == "init":
            check_orbit_connected(message)
        return message
