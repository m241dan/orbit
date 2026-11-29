"""Captures Kiro's ACP transcripts as the fixtures orbit's ACP runtime is tested against.

A developer tool, run by hand with ``uv run python scripts/capture_kiro_acp_fixtures.py`` on a
machine where ``kiro-cli`` 2.32.0 or later is installed and logged in; the checks never run it.
It serves orbit's real MCP host on localhost with a test token per process, writes a temporary
Kiro V3 agent config that reaches it, drives ``kiro-cli acp --agent-engine v3`` through a
minimal JSON-RPC client a few ways, normal turns and failures, and saves every message both
ways, anonymised, under ``tests/fixtures/kiro/acp/``. Fixture names given as arguments, such as
``shell``, capture only those; the resume's two are captured together. Each run spends a few
Kiro credits.
"""

import asyncio
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from orbit.agent.application.ports import CallHandler, Reply
from orbit.agent.domain.roles import COMPLETE_TASK, GET_TASK, REPORT_PROGRESS
from orbit.agent.external.mcp_host import McpHost

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "kiro" / "acp"
AGENTS = Path.home() / ".kiro" / "agents"
AGENT = "orbit-capture"
SERVER = "orbit"
RUN_SECONDS = 300
STOP_SECONDS = 10
LINE_LIMIT = 16 * 1024 * 1024

HOME = "/home/user"
TOKEN = "TOKEN"
REQUEST = "REQUEST"
EMAIL = "user@example.com"
SESSION_PREFIX = "sess_"
SESSION = "00000000-0000-0000-0000-{:012d}"
UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
REQUEST_ID = re.compile(rf"(?i)(request[ _-]?id\W{{1,4}}){UUID}")
SESSION_KEYS = frozenset({"sessionId"})
REQUEST_KEYS = frozenset({"requestId", "requestIds", "request_id"})
WHOAMI_EMAIL = re.compile(r"(?m)^Email:\s*(\S+@\S+)\s*$")

PROMPT = (
    "You are an orbit agent. Orbit hands out tasks and verifies the work through the tools of"
    " its MCP server. When asked to fetch your task, call get_task, then do exactly what it says."
)
TASK = (
    "Capture this run for orbit's fixtures: call report_progress with the note `capturing`,"
    " then call complete_task with the summary `done`. Do nothing else."
)
REPLIES = {
    GET_TASK: TASK,
    REPORT_PROGRESS: "Noted.",
    COMPLETE_TASK: "Verified: the work is done.",
}
TOOLS = (GET_TASK, REPORT_PROGRESS, COMPLETE_TASK)

CLIENT_CAPABILITIES = {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}
METHOD_NOT_FOUND = -32601
PERMISSION = "session/request_permission"
REJECT_KINDS = ("reject_once", "reject_always")

FIRST_MODEL = "claude-haiku-4.5"
SECOND_MODEL = "claude-sonnet-4.5"
REMEMBER = "Remember the number 7421, then reply ok"
RECALL = "What number did I ask you to remember? Then call get_task"
OUTAGE = {
    "HTTPS_PROXY": "http://127.0.0.1:9",
    "HTTP_PROXY": "http://127.0.0.1:9",
    "NO_PROXY": "127.0.0.1,localhost",
}
BAD_MODEL = "no-such-model"

# What an agent's config lets it do: orbit's tools and ``read``, all allowed; ``read`` and
# ``write`` with only reading allowed, so that writing asks for permission; or orbit's tools and
# every built-in, the shell's included, all allowed, as orbit's ``shell`` workspace level does.
Permissions = Literal["trusted", "read-only", "shell"]
# Where an agent's config points orbit's MCP server: at orbit's host, or at a closed port.
Reach = Literal["host", "closed-port"]
BUILTINS: dict[Permissions, list[str]] = {
    "trusted": ["read"],
    "read-only": ["read", "write"],
    "shell": ["@builtin"],
}
SHELL = "Run the shell command `echo hi` and reply with what it printed"


@dataclass
class Calls:
    """The calls orbit's host answered, as ``(token, tool)`` pairs, and those it refused."""

    answered: list[tuple[str, str]] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)


def make_handler(tokens: set[str], calls: Calls) -> CallHandler:
    """A call handler that answers the capture's task for any of ``tokens`` and refuses anyone
    else, noting each call in ``calls``."""

    async def handle(caller: str, tool: str, arguments: dict[str, Any]) -> Reply:
        if caller not in tokens or tool not in REPLIES:
            calls.refused.append(f"{tool}({json.dumps(arguments)})")
            return Reply("Refused: unknown token or tool.", is_error=True)
        calls.answered.append((caller, tool))
        return Reply(REPLIES[tool])

    return handle


def permission_rules(permissions: Permissions) -> list[dict[str, Any]]:
    """The permission rules of an agent config that lets the agent do ``permissions``."""
    orbit = {
        "capability": "mcp",
        "match": [f"{SERVER}/{tool}" for tool in TOOLS],
        "effect": "allow",
    }
    read = {"capability": "fs_read", "effect": "allow"}
    builtin = {"capability": "builtin", "effect": "allow"}
    rules: dict[Permissions, list[dict[str, Any]]] = {
        "trusted": [orbit, read],
        "read-only": [read],
        "shell": [orbit, builtin],
    }
    return rules[permissions]


def agent_config(
    name: str, url: str, token: str, model: str | None = None, permissions: Permissions = "trusted"
) -> dict[str, Any]:
    """The Kiro V3 agent config ``name`` that reaches orbit's host at ``url`` with ``token``,
    with orbit's capture tools and Kiro's built-ins as ``permissions`` says, on ``model``."""
    return {
        "name": name,
        "prompt": PROMPT,
        **({"model": model} if model is not None else {}),
        "mcpServers": {
            SERVER: {"url": url, "headers": {"Authorization": f"Bearer {token}"}},
        },
        "includeMcpJson": False,
        "tools": [*(f"@{SERVER}/{tool}" for tool in TOOLS), *BUILTINS[permissions]],
        "permissions": {"rules": permission_rules(permissions)},
    }


@dataclass(frozen=True)
class Agent:
    """A temporary agent config: its name, token, model and permissions."""

    name: str
    token: str
    model: str | None = None
    permissions: Permissions = "trusted"

    @property
    def path(self) -> Path:
        """The file Kiro reads this agent's config from."""
        return AGENTS / f"{self.name}.json"

    def write(self, url: str) -> None:
        """Write this agent's config, reaching orbit's host at ``url``."""
        AGENTS.mkdir(parents=True, exist_ok=True)
        config = agent_config(self.name, url, self.token, self.model, self.permissions)
        self.path.write_text(json.dumps(config, indent=2) + "\n")

    def remove(self) -> None:
        """Remove this agent's config, if it's there."""
        self.path.unlink(missing_ok=True)


def make_agent(
    suffix: str, model: str | None = None, permissions: Permissions = "trusted"
) -> Agent:
    """A new agent named ``orbit-capture-<suffix>`` with a fresh token."""
    return Agent(f"{AGENT}-{suffix}", secrets.token_urlsafe(32), model, permissions)


def closed_url() -> str:
    """An MCP URL on a localhost port nothing listens on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"http://127.0.0.1:{port}/mcp"


def is_response(message: dict[str, Any], request_id: int) -> bool:
    """Whether ``message`` is the response to request ``request_id``."""
    return message.get("id") == request_id and "method" not in message


def is_orbit_status(message: dict[str, Any], status: str) -> bool:
    """Whether ``message`` is Kiro's status saying orbit's MCP server is ``status``."""
    servers = message.get("params", {}).get("servers", [])
    return message.get("method") == "_kiro/mcp/status" and any(
        server.get("name") == SERVER and server.get("status") == status for server in servers
    )


def is_orbit_connected(message: dict[str, Any]) -> bool:
    """Whether ``message`` is Kiro's status saying orbit's MCP server is connected."""
    return is_orbit_status(message, "connected")


def is_orbit_failed(message: dict[str, Any]) -> bool:
    """Whether ``message`` is Kiro's status saying orbit's MCP server failed."""
    return is_orbit_status(message, "failed")


def is_message_chunk(message: dict[str, Any]) -> bool:
    """Whether ``message`` is an update carrying a chunk of the agent's reply."""
    update = message.get("params", {}).get("update", {})
    return message.get("method") == "session/update" and (
        update.get("sessionUpdate") == "agent_message_chunk"
    )


def permission_outcome(request: dict[str, Any]) -> dict[str, Any]:
    """The answer to Kiro's permission ``request``: the option whose kind is ``reject_once``,
    else ``reject_always``, else cancelled."""
    options = request.get("params", {}).get("options", [])
    chosen = next(
        (option for kind in REJECT_KINDS for option in options if option.get("kind") == kind),
        None,
    )
    if chosen is None:
        return {"outcome": {"outcome": "cancelled"}}
    return {"outcome": {"outcome": "selected", "optionId": chosen["optionId"]}}


class AcpClient:
    """A minimal ACP client over a ``kiro-cli acp`` process, recording every message both
    ways in ``transcript`` as ``{"direction", "message"}`` objects. It rejects Kiro's
    permission requests and refuses its other requests as unknown."""

    def __init__(self, process: asyncio.subprocess.Process) -> None:
        self.process = process
        self.transcript: list[dict[str, Any]] = []
        self.next_id = 0

    async def send(self, message: dict[str, Any]) -> None:
        """Send ``message`` to Kiro, recording it."""
        assert self.process.stdin is not None
        self.transcript.append({"direction": "in", "message": message})
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        await self.process.stdin.drain()

    async def receive(self) -> dict[str, Any]:
        """The next message Kiro sends, recorded; Kiro's requests are answered."""
        assert self.process.stdout is not None
        line = await self.process.stdout.readline()
        if not line:
            raise EOFError("kiro-cli closed its output")
        message: dict[str, Any] = json.loads(line)
        self.transcript.append({"direction": "out", "message": message})
        if "method" in message and "id" in message:
            await self.answer(message)
        return message

    async def answer(self, request: dict[str, Any]) -> None:
        """Reject Kiro's permission ``request``, or refuse any other ``request``."""
        if request["method"] != PERMISSION:
            await self.refuse(request)
            return
        await self.send(
            {"jsonrpc": "2.0", "id": request["id"], "result": permission_outcome(request)}
        )

    async def refuse(self, request: dict[str, Any]) -> None:
        """Answer Kiro's ``request`` with "method not found"."""
        error = {"code": METHOD_NOT_FOUND, "message": f"Unknown method {request['method']}"}
        await self.send({"jsonrpc": "2.0", "id": request["id"], "error": error})

    async def read_until(self, done: Callable[[dict[str, Any]], bool]) -> list[dict[str, Any]]:
        """The messages Kiro sends up to and including the first that is ``done``."""
        messages = [await self.receive()]
        while not done(messages[-1]):
            messages.append(await self.receive())
        return messages

    async def start_request(self, method: str, params: dict[str, Any]) -> int:
        """Send request ``method`` with ``params`` without waiting for its response; its id."""
        self.next_id += 1
        request_id = self.next_id
        await self.send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        return request_id

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        """Send the notification ``method`` with ``params``."""
        await self.send({"jsonrpc": "2.0", "method": method, "params": params})

    async def request(self, method: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Send request ``method`` with ``params``; the messages Kiro sends up to and including
        its response."""
        request_id = await self.start_request(method, params)
        return await self.read_until(lambda message: is_response(message, request_id))

    async def request_until(
        self, method: str, params: dict[str, Any], done: Callable[[dict[str, Any]], bool]
    ) -> list[dict[str, Any]]:
        """Send request ``method`` with ``params``; the messages Kiro sends up to its response
        and the first that is ``done``, whichever comes last."""
        messages = await self.request(method, params)
        if any(done(message) for message in messages):
            return messages
        return messages + await self.read_until(done)

    async def request_connected(self, method: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Send request ``method`` with ``params``; the messages Kiro sends up to its response
        and orbit's server connected, whichever comes last."""
        return await self.request_until(method, params, is_orbit_connected)

    async def initialize(self) -> None:
        """Send ``initialize`` and wait for its response."""
        await self.request(
            "initialize", {"protocolVersion": 1, "clientCapabilities": CLIENT_CAPABILITIES}
        )

    async def prompt(self, session: str, text: str) -> list[dict[str, Any]]:
        """Prompt ``session`` with ``text``; the messages up to and including the response."""
        return await self.request("session/prompt", prompt_params(session, text))


def prompt_params(session: str, text: str) -> dict[str, Any]:
    """The parameters of a ``session/prompt`` sending ``text`` to ``session``."""
    return {"sessionId": session, "prompt": [{"type": "text", "text": text}]}


def new_session_params(agent: Agent, cwd: Path) -> dict[str, Any]:
    """The parameters of a ``session/new`` in ``cwd`` on ``agent``'s config."""
    return {"cwd": str(cwd), "mcpServers": [], "_meta": {"kiro": {"modeId": agent.name}}}


async def start_kiro(env: Mapping[str, str]) -> asyncio.subprocess.Process:
    """A ``kiro-cli acp`` process on the V3 engine with ``env`` added to our environment, its
    stderr going to ours."""
    return await asyncio.create_subprocess_exec(
        "kiro-cli",
        "acp",
        "--agent-engine",
        "v3",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        env={**os.environ, **env},
        limit=LINE_LIMIT,
    )


async def stop_kiro(process: asyncio.subprocess.Process) -> None:
    """Stop ``process`` with SIGTERM, killing it if it outlasts ``STOP_SECONDS``."""
    if process.returncode is None:
        process.send_signal(signal.SIGTERM)
    try:
        await asyncio.wait_for(process.wait(), STOP_SECONDS)
    except TimeoutError:
        process.kill()
        await process.wait()


async def drive(
    body: Callable[[AcpClient], Any], env: Mapping[str, str] | None = None
) -> list[dict[str, Any]]:
    """The transcript of one ``kiro-cli acp`` process, with ``env`` added to its environment,
    driven by ``body``, stopped however it ends and if it outlasts ``RUN_SECONDS``."""
    process = await start_kiro(env or {})
    client = AcpClient(process)
    try:
        await asyncio.wait_for(body(client), RUN_SECONDS)
    finally:
        await stop_kiro(process)
    return client.transcript


async def new_session(client: AcpClient, agent: Agent, cwd: Path) -> str:
    """Start a session in ``cwd`` on ``agent``'s config, waiting for orbit's server; its id."""
    await client.initialize()
    messages = await client.request_connected("session/new", new_session_params(agent, cwd))
    response = next(message for message in messages if is_response(message, client.next_id))
    session: str = response["result"]["sessionId"]
    return session


# How a run drives its process: the client, the run's agent, the working directory and the
# run's message.
Steps = Callable[[AcpClient, Agent, Path, str], Awaitable[None]]


async def prompt_once(client: AcpClient, agent: Agent, cwd: Path, message: str) -> None:
    """Start a session and prompt it with ``message``, waiting for the response."""
    session = await new_session(client, agent, cwd)
    await client.prompt(session, message)


async def cancel_after_first_chunk(
    client: AcpClient, agent: Agent, cwd: Path, message: str
) -> None:
    """Start a session, prompt it with ``message``, send ``session/cancel`` after the first
    chunk of the reply, and wait for the prompt's response."""
    session = await new_session(client, agent, cwd)
    request_id = await client.start_request("session/prompt", prompt_params(session, message))
    await client.read_until(is_message_chunk)
    await client.notify("session/cancel", {"sessionId": session})
    await client.read_until(lambda reply: is_response(reply, request_id))


async def open_session(client: AcpClient, agent: Agent, cwd: Path, message: str) -> None:
    """Start a session on a config whose orbit server can't be reached, waiting for its
    response and orbit's server failed, whichever comes last; ``message`` isn't sent."""
    await client.initialize()
    await client.request_until("session/new", new_session_params(agent, cwd), is_orbit_failed)


async def load_unknown_session(client: AcpClient, agent: Agent, cwd: Path, message: str) -> None:
    """Load a made-up session in ``cwd``, waiting for the response; ``message`` isn't sent."""
    await client.initialize()
    session = f"{SESSION_PREFIX}{uuid.uuid4()}"
    await client.request("session/load", {"sessionId": session, "cwd": str(cwd), "mcpServers": []})


@dataclass(frozen=True)
class Run:
    """A single-process run to capture: the fixture's name, the prompt it sends, how it drives
    the process, the environment it adds, and its agent's model, permissions and reach."""

    name: str
    message: str = ""
    steps: Steps = prompt_once
    env: Mapping[str, str] = field(default_factory=dict)
    model: str | None = None
    permissions: Permissions = "trusted"
    reach: Reach = "host"


RUNS = (
    Run("plain", "Say ok"),
    Run("orbit-tools", "Fetch your task and do it"),
    Run(
        "permission-rejected",
        "Create a file named note.txt containing hi",
        permissions="read-only",
    ),
    Run("shell", SHELL, permissions="shell"),
    Run("cancel", "Count slowly from 1 to 200, one number per line", cancel_after_first_chunk),
    Run("outage", "Say ok", env=OUTAGE),
    Run("bad-model", "Say ok", model=BAD_MODEL),
    Run("mcp-unreachable", steps=open_session, reach="closed-port"),
    Run("unknown-session", steps=load_unknown_session),
)
RESUME = ("resume-first", "resume-second")


def fixture_names() -> list[str]:
    """The names of every fixture the script captures, without their extension."""
    return [run.name for run in RUNS] + list(RESUME)


async def capture_first(agent: Agent, url: str, cwd: Path) -> tuple[list[dict[str, Any]], str]:
    """The transcript of the resume's first process on ``agent``, and its session id."""
    sessions: list[str] = []

    async def body(client: AcpClient) -> None:
        sessions.append(await new_session(client, agent, cwd))
        await client.prompt(sessions[0], REMEMBER)

    agent.write(url)
    try:
        return await drive(body), sessions[0]
    finally:
        agent.remove()


async def capture_second(agent: Agent, url: str, cwd: Path, session: str) -> list[dict[str, Any]]:
    """The transcript of the resume's second process, loading ``session`` and moving it to
    ``agent``'s config before asking what it remembers."""

    async def body(client: AcpClient) -> None:
        await client.initialize()
        await client.request(
            "session/load", {"sessionId": session, "cwd": str(cwd), "mcpServers": []}
        )
        await client.request_connected(
            "session/set_mode", {"sessionId": session, "modeId": agent.name}
        )
        await client.prompt(session, RECALL)

    agent.write(url)
    try:
        return await drive(body)
    finally:
        agent.remove()


def model_option(update: dict[str, Any]) -> dict[str, Any] | None:
    """The model option among the config options of Kiro's session ``update``, if it has one."""
    options = update.get("configOptions", [])
    return next((option for option in options if option.get("category") == "model"), None)


def is_on_model(transcript: list[dict[str, Any]], model: str) -> bool:
    """Whether any ``config_option_update`` Kiro sent in ``transcript`` has ``model`` as its
    model option's current value."""
    updates = [
        line["message"].get("params", {}).get("update", {})
        for line in transcript
        if line["direction"] == "out"
    ]
    return any(
        update.get("sessionUpdate") == "config_option_update"
        and (model_option(update) or {}).get("currentValue") == model
        for update in updates
    )


def strings_under(value: Any, keys: frozenset[str]) -> Iterator[str]:
    """The strings anywhere in the JSON ``value`` under one of ``keys``, alone or in a list,
    in order."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from (strings_in(item) if key in keys else strings_under(item, keys))
    elif isinstance(value, list):
        for item in value:
            yield from strings_under(item, keys)


def strings_in(value: Any) -> list[str]:
    """``value`` if it's a string, or the strings in it if it's a list."""
    items = value if isinstance(value, list) else [value]
    return [item for item in items if isinstance(item, str)]


def parsed(line: str) -> Any:
    """The JSON value on ``line``, or None if it isn't JSON."""
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return None


def json_values(text: str) -> list[Any]:
    """The JSON values on the lines of ``text`` that are JSON."""
    return [value for line in text.splitlines() if (value := parsed(line)) is not None]


def numbered_sessions(values: list[Any]) -> dict[str, str]:
    """Each session id's uuid in the JSON ``values``, its ``sess_`` prefix dropped, and the
    numbered uuid that replaces it, in order of first appearance."""
    sessions = strings_under(values, SESSION_KEYS)
    uuids = list(dict.fromkeys(session.removeprefix(SESSION_PREFIX) for session in sessions))
    return {uuid: SESSION.format(number) for number, uuid in enumerate(uuids, start=1)}


def request_ids(values: list[Any]) -> dict[str, str]:
    """Each request id in the JSON ``values``, and the placeholder that replaces it."""
    return {request: REQUEST for request in strings_under(values, REQUEST_KEYS)}


def replaced(text: str, replacements: Iterable[tuple[str, str]]) -> str:
    """``text`` with each ``(old, new)`` of ``replacements`` replaced in turn."""
    result = text
    for old, new in replacements:
        result = result.replace(old, new)
    return result


def anonymised(output: str, tokens: Iterable[str], home: str, email: str | None) -> str:
    """``output``, JSON lines and any other lines kept as they are, with ``home`` as
    ``/home/user``, each of ``tokens`` as ``TOKEN``, ``email`` as ``user@example.com``,
    session ids numbered from ``…0001`` behind their ``sess_`` prefix and request ids as
    ``REQUEST``."""
    secret = [(home, HOME), *((token, TOKEN) for token in tokens)]
    text = replaced(output, [*secret, *([(email, EMAIL)] if email else [])])
    values = json_values(text)
    ids = {**numbered_sessions(values), **request_ids(values)}
    return REQUEST_ID.sub(rf"\g<1>{REQUEST}", replaced(text, ids.items()))


def logged_in_email() -> str | None:
    """The email ``kiro-cli whoami`` says is logged in, if it says one."""
    whoami = subprocess.run(["kiro-cli", "whoami"], capture_output=True, text=True, check=False)
    match = WHOAMI_EMAIL.search(whoami.stdout + whoami.stderr)
    return match.group(1) if match else None


def save(name: str, transcript: list[dict[str, Any]], tokens: list[str]) -> None:
    """Save ``transcript`` as fixture ``name``, anonymised."""
    text = "".join(json.dumps(line) + "\n" for line in transcript)
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / f"{name}.jsonl").write_text(
        anonymised(text, tokens, str(Path.home()), logged_in_email())
    )


def tokens_seen(calls: Calls, since: int, agents: Iterable[Agent]) -> dict[str, list[str]]:
    """The tools each of ``agents`` called on orbit's host since call ``since``, by name."""
    return {
        agent.name: [tool for token, tool in calls.answered[since:] if token == agent.token]
        for agent in agents
    }


async def capture_runs(
    tokens: set[str], url: str, calls: Calls, cwd: Path, names: frozenset[str]
) -> None:
    """Capture each of ``RUNS`` among ``names``, each on an agent and token of its own."""
    for run in (run for run in RUNS if run.name in names):
        print(f"Capturing {run.name}…", file=sys.stderr)
        before = len(calls.answered)
        agent = make_agent(run.name, run.model, run.permissions)
        tokens.add(agent.token)
        transcript, used = await capture_run_with(run, agent, url, cwd)
        save(run.name, transcript, [used.token])
        print(f"  orbit answered {tokens_seen(calls, before, [used])}", file=sys.stderr)


async def capture_run_with(
    run: Run, agent: Agent, url: str, cwd: Path
) -> tuple[list[dict[str, Any]], Agent]:
    """The transcript of ``run`` on ``agent``, reaching orbit's host at ``url`` unless the run
    reaches a closed port."""
    agent.write(url if run.reach == "host" else closed_url())

    async def body(client: AcpClient) -> None:
        await run.steps(client, agent, cwd, run.message)

    try:
        return await drive(body, run.env), agent
    finally:
        agent.remove()


async def capture_resume(tokens: set[str], url: str, calls: Calls, cwd: Path) -> None:
    """Capture a conversation carried across two processes, each on its own config, token and
    model, and report which tokens orbit's host saw in each."""
    first, second = make_agent("resume-a", FIRST_MODEL), make_agent("resume-b", SECOND_MODEL)
    tokens.update({first.token, second.token})
    print("Capturing resume-first…", file=sys.stderr)
    before = len(calls.answered)
    first_transcript, session = await capture_first(first, url, cwd)
    print(f"  orbit answered {tokens_seen(calls, before, [first, second])}", file=sys.stderr)
    print("Capturing resume-second…", file=sys.stderr)
    middle = len(calls.answered)
    second_transcript = await capture_second(second, url, cwd, session)
    print(f"  orbit answered {tokens_seen(calls, middle, [first, second])}", file=sys.stderr)
    print(f"  model update shows {SECOND_MODEL}: {is_on_model(second_transcript, SECOND_MODEL)}")
    both = [first.token, second.token]
    save(RESUME[0], first_transcript, both)
    save(RESUME[1], second_transcript, both)


async def main(names: frozenset[str]) -> None:
    """Capture the fixtures among ``names``, stopping the host however it ends."""
    tokens: set[str] = set()
    calls = Calls()
    host = McpHost()
    try:
        url = await host.start(make_handler(tokens, calls))
        with tempfile.TemporaryDirectory(prefix="orbit-capture-") as cwd:
            await capture_runs(tokens, url, calls, Path(cwd), names)
            if names & set(RESUME):
                await capture_resume(tokens, url, calls, Path(cwd))
    finally:
        for config in AGENTS.glob(f"{AGENT}-*.json"):
            config.unlink(missing_ok=True)
        await host.stop()
    if calls.refused:
        print(f"Orbit refused: {calls.refused}", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main(frozenset(sys.argv[1:] or fixture_names())))
