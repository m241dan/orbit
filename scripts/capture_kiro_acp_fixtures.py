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
from orbit.agent.external.mcp_stdio import MAX_MCP_LINE_BYTES

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "kiro" / "acp"
AGENTS = Path.home() / ".kiro" / "agents"
AGENT = "orbit-capture"
SERVER = "orbit"
RUN_SECONDS = 300
STOP_SECONDS = 10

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

Permissions = Literal["trusted", "read-only", "shell"]
Reach = Literal["host", "closed-port"]
BUILTINS: dict[Permissions, list[str]] = {
    "trusted": ["read"],
    "read-only": ["read", "write"],
    "shell": ["@builtin"],
}
SHELL = "Run the shell command `echo hi` and reply with what it printed"


@dataclass
class Calls:
    answered: list[tuple[str, str]] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)


def make_handler(tokens: set[str], calls: Calls) -> CallHandler:
    async def handle(caller: str, tool: str, arguments: dict[str, Any]) -> Reply:
        if caller not in tokens or tool not in REPLIES:
            calls.refused.append(f"{tool}({json.dumps(arguments)})")
            return Reply("Refused: unknown token or tool.", is_error=True)
        calls.answered.append((caller, tool))
        return Reply(REPLIES[tool])

    return handle


def make_permission_rules(permissions: Permissions) -> list[dict[str, Any]]:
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


def make_agent_config(
    name: str, url: str, token: str, model: str | None = None, permissions: Permissions = "trusted"
) -> dict[str, Any]:
    return {
        "name": name,
        "prompt": PROMPT,
        **({"model": model} if model is not None else {}),
        "mcpServers": {
            SERVER: {"url": url, "headers": {"Authorization": f"Bearer {token}"}},
        },
        "includeMcpJson": False,
        "tools": [*(f"@{SERVER}/{tool}" for tool in TOOLS), *BUILTINS[permissions]],
        "permissions": {"rules": make_permission_rules(permissions)},
    }


@dataclass(frozen=True)
class Agent:
    name: str
    token: str
    model: str | None = None
    permissions: Permissions = "trusted"

    @property
    def path(self) -> Path:
        return AGENTS / f"{self.name}.json"

    def write(self, url: str) -> None:
        AGENTS.mkdir(parents=True, exist_ok=True)
        config = make_agent_config(self.name, url, self.token, self.model, self.permissions)
        self.path.write_text(json.dumps(config, indent=2) + "\n")

    def remove(self) -> None:
        self.path.unlink(missing_ok=True)


def make_agent(
    suffix: str, model: str | None = None, permissions: Permissions = "trusted"
) -> Agent:
    return Agent(f"{AGENT}-{suffix}", secrets.token_urlsafe(32), model, permissions)


def pick_closed_url() -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"http://127.0.0.1:{port}/mcp"


def is_response(message: dict[str, Any], request_id: int) -> bool:
    return message.get("id") == request_id and "method" not in message


def is_orbit_status(message: dict[str, Any], status: str) -> bool:
    servers = message.get("params", {}).get("servers", [])
    return message.get("method") == "_kiro/mcp/status" and any(
        server.get("name") == SERVER and server.get("status") == status for server in servers
    )


def is_orbit_connected(message: dict[str, Any]) -> bool:
    return is_orbit_status(message, "connected")


def is_orbit_failed(message: dict[str, Any]) -> bool:
    return is_orbit_status(message, "failed")


def is_message_chunk(message: dict[str, Any]) -> bool:
    update = message.get("params", {}).get("update", {})
    return message.get("method") == "session/update" and (
        update.get("sessionUpdate") == "agent_message_chunk"
    )


def choose_permission_outcome(request: dict[str, Any]) -> dict[str, Any]:
    options = request.get("params", {}).get("options", [])
    chosen = next(
        (option for kind in REJECT_KINDS for option in options if option.get("kind") == kind),
        None,
    )
    if chosen is None:
        return {"outcome": {"outcome": "cancelled"}}
    return {"outcome": {"outcome": "selected", "optionId": chosen["optionId"]}}


class AcpClient:
    """A minimal ACP client over a ``kiro-cli acp`` process, recording every message both ways in
    ``transcript``. It rejects Kiro's permission requests and refuses its other requests as
    unknown."""

    def __init__(self, process: asyncio.subprocess.Process) -> None:
        self.process = process
        self.transcript: list[dict[str, Any]] = []
        self.next_id = 0

    async def send(self, message: dict[str, Any]) -> None:
        assert self.process.stdin is not None
        self.transcript.append({"direction": "in", "message": message})
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        await self.process.stdin.drain()

    async def receive(self) -> dict[str, Any]:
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
        if request["method"] != PERMISSION:
            await self.refuse(request)
            return
        await self.send(
            {"jsonrpc": "2.0", "id": request["id"], "result": choose_permission_outcome(request)}
        )

    async def refuse(self, request: dict[str, Any]) -> None:
        error = {"code": METHOD_NOT_FOUND, "message": f"Unknown method {request['method']}"}
        await self.send({"jsonrpc": "2.0", "id": request["id"], "error": error})

    async def read_until(self, done: Callable[[dict[str, Any]], bool]) -> list[dict[str, Any]]:
        messages = [await self.receive()]
        while not done(messages[-1]):
            messages.append(await self.receive())
        return messages

    async def start_request(self, method: str, params: dict[str, Any]) -> int:
        self.next_id += 1
        request_id = self.next_id
        await self.send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        return request_id

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        await self.send({"jsonrpc": "2.0", "method": method, "params": params})

    async def request(self, method: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        request_id = await self.start_request(method, params)
        return await self.read_until(lambda message: is_response(message, request_id))

    async def request_until(
        self, method: str, params: dict[str, Any], done: Callable[[dict[str, Any]], bool]
    ) -> list[dict[str, Any]]:
        messages = await self.request(method, params)
        if any(done(message) for message in messages):
            return messages
        return messages + await self.read_until(done)

    async def request_connected(self, method: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        return await self.request_until(method, params, is_orbit_connected)

    async def send_initialize(self) -> None:
        await self.request(
            "initialize", {"protocolVersion": 1, "clientCapabilities": CLIENT_CAPABILITIES}
        )

    async def send_prompt(self, session: str, text: str) -> list[dict[str, Any]]:
        return await self.request("session/prompt", make_prompt_params(session, text))


def make_prompt_params(session: str, text: str) -> dict[str, Any]:
    return {"sessionId": session, "prompt": [{"type": "text", "text": text}]}


def make_new_session_params(agent: Agent, cwd: Path) -> dict[str, Any]:
    return {"cwd": str(cwd), "mcpServers": [], "_meta": {"kiro": {"modeId": agent.name}}}


async def start_kiro(env: Mapping[str, str]) -> asyncio.subprocess.Process:
    return await asyncio.create_subprocess_exec(
        "kiro-cli",
        "acp",
        "--agent-engine",
        "v3",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        env={**os.environ, **env},
        limit=MAX_MCP_LINE_BYTES,
    )


async def stop_kiro(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        process.send_signal(signal.SIGTERM)
    try:
        await asyncio.wait_for(process.wait(), STOP_SECONDS)
    except TimeoutError:
        process.kill()
        await process.wait()


async def run_kiro(
    body: Callable[[AcpClient], Any], env: Mapping[str, str] | None = None
) -> list[dict[str, Any]]:
    process = await start_kiro(env or {})
    client = AcpClient(process)
    try:
        await asyncio.wait_for(body(client), RUN_SECONDS)
    finally:
        await stop_kiro(process)
    return client.transcript


async def start_session(client: AcpClient, agent: Agent, cwd: Path) -> str:
    await client.send_initialize()
    messages = await client.request_connected("session/new", make_new_session_params(agent, cwd))
    response = next(message for message in messages if is_response(message, client.next_id))
    session: str = response["result"]["sessionId"]
    return session


Steps = Callable[[AcpClient, Agent, Path, str], Awaitable[None]]


async def run_one_prompt(client: AcpClient, agent: Agent, cwd: Path, message: str) -> None:
    session = await start_session(client, agent, cwd)
    await client.send_prompt(session, message)


async def cancel_after_first_chunk(
    client: AcpClient, agent: Agent, cwd: Path, message: str
) -> None:
    session = await start_session(client, agent, cwd)
    request_id = await client.start_request("session/prompt", make_prompt_params(session, message))
    await client.read_until(is_message_chunk)
    await client.notify("session/cancel", {"sessionId": session})
    await client.read_until(lambda reply: is_response(reply, request_id))


async def open_session(client: AcpClient, agent: Agent, cwd: Path, message: str) -> None:
    await client.send_initialize()
    await client.request_until("session/new", make_new_session_params(agent, cwd), is_orbit_failed)


async def load_unknown_session(client: AcpClient, agent: Agent, cwd: Path, message: str) -> None:
    await client.send_initialize()
    session = f"{SESSION_PREFIX}{uuid.uuid4()}"
    await client.request("session/load", {"sessionId": session, "cwd": str(cwd), "mcpServers": []})


@dataclass(frozen=True)
class Run:
    name: str
    message: str = ""
    steps: Steps = run_one_prompt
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


def list_fixture_names() -> list[str]:
    return [run.name for run in RUNS] + list(RESUME)


async def capture_first(agent: Agent, url: str, cwd: Path) -> tuple[list[dict[str, Any]], str]:
    sessions: list[str] = []

    async def run_body(client: AcpClient) -> None:
        sessions.append(await start_session(client, agent, cwd))
        await client.send_prompt(sessions[0], REMEMBER)

    agent.write(url)
    try:
        return await run_kiro(run_body), sessions[0]
    finally:
        agent.remove()


async def capture_second(agent: Agent, url: str, cwd: Path, session: str) -> list[dict[str, Any]]:
    async def run_body(client: AcpClient) -> None:
        await client.send_initialize()
        await client.request(
            "session/load", {"sessionId": session, "cwd": str(cwd), "mcpServers": []}
        )
        await client.request_connected(
            "session/set_mode", {"sessionId": session, "modeId": agent.name}
        )
        await client.send_prompt(session, RECALL)

    agent.write(url)
    try:
        return await run_kiro(run_body)
    finally:
        agent.remove()


def find_model_option(update: dict[str, Any]) -> dict[str, Any] | None:
    options = update.get("configOptions", [])
    return next((option for option in options if option.get("category") == "model"), None)


def is_on_model(transcript: list[dict[str, Any]], model: str) -> bool:
    updates = [
        line["message"].get("params", {}).get("update", {})
        for line in transcript
        if line["direction"] == "out"
    ]
    return any(
        update.get("sessionUpdate") == "config_option_update"
        and (find_model_option(update) or {}).get("currentValue") == model
        for update in updates
    )


def collect_strings_under(value: Any, keys: frozenset[str]) -> Iterator[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield from (collect_strings(item) if key in keys else collect_strings_under(item, keys))
    elif isinstance(value, list):
        for item in value:
            yield from collect_strings_under(item, keys)


def collect_strings(value: Any) -> list[str]:
    items = value if isinstance(value, list) else [value]
    return [item for item in items if isinstance(item, str)]


def parse_line(line: str) -> Any:
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return None


def parse_json_values(text: str) -> list[Any]:
    return [value for line in text.splitlines() if (value := parse_line(line)) is not None]


def number_sessions(values: list[Any]) -> dict[str, str]:
    sessions = collect_strings_under(values, SESSION_KEYS)
    uuids = list(dict.fromkeys(session.removeprefix(SESSION_PREFIX) for session in sessions))
    return {uuid: SESSION.format(number) for number, uuid in enumerate(uuids, start=1)}


def request_ids(values: list[Any]) -> dict[str, str]:
    return {request: REQUEST for request in collect_strings_under(values, REQUEST_KEYS)}


def replace_all(text: str, replacements: Iterable[tuple[str, str]]) -> str:
    result = text
    for old, new in replacements:
        result = result.replace(old, new)
    return result


def redact_output(output: str, tokens: Iterable[str], home: str, email: str | None) -> str:
    secret = [(home, HOME), *((token, TOKEN) for token in tokens)]
    text = replace_all(output, [*secret, *([(email, EMAIL)] if email else [])])
    values = parse_json_values(text)
    ids = {**number_sessions(values), **request_ids(values)}
    return REQUEST_ID.sub(rf"\g<1>{REQUEST}", replace_all(text, ids.items()))


def find_logged_in_email() -> str | None:
    whoami = subprocess.run(["kiro-cli", "whoami"], capture_output=True, text=True, check=False)
    match = WHOAMI_EMAIL.search(whoami.stdout + whoami.stderr)
    return match.group(1) if match else None


def save(name: str, transcript: list[dict[str, Any]], tokens: list[str]) -> None:
    text = "".join(json.dumps(line) + "\n" for line in transcript)
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / f"{name}.jsonl").write_text(
        redact_output(text, tokens, str(Path.home()), find_logged_in_email())
    )


def list_answered_tools(calls: Calls, since: int, agents: Iterable[Agent]) -> dict[str, list[str]]:
    return {
        agent.name: [tool for token, tool in calls.answered[since:] if token == agent.token]
        for agent in agents
    }


async def capture_runs(
    tokens: set[str], url: str, calls: Calls, cwd: Path, names: frozenset[str]
) -> None:
    for run in (run for run in RUNS if run.name in names):
        print(f"Capturing {run.name}…", file=sys.stderr)
        before = len(calls.answered)
        agent = make_agent(run.name, run.model, run.permissions)
        tokens.add(agent.token)
        transcript, used = await capture_run_with(run, agent, url, cwd)
        save(run.name, transcript, [used.token])
        print(f"  orbit answered {list_answered_tools(calls, before, [used])}", file=sys.stderr)


async def capture_run_with(
    run: Run, agent: Agent, url: str, cwd: Path
) -> tuple[list[dict[str, Any]], Agent]:
    agent.write(url if run.reach == "host" else pick_closed_url())

    async def run_body(client: AcpClient) -> None:
        await run.steps(client, agent, cwd, run.message)

    try:
        return await run_kiro(run_body, run.env), agent
    finally:
        agent.remove()


async def capture_resume(tokens: set[str], url: str, calls: Calls, cwd: Path) -> None:
    first, second = make_agent("resume-a", FIRST_MODEL), make_agent("resume-b", SECOND_MODEL)
    tokens.update({first.token, second.token})
    print("Capturing resume-first…", file=sys.stderr)
    before = len(calls.answered)
    first_transcript, session = await capture_first(first, url, cwd)
    print(
        f"  orbit answered {list_answered_tools(calls, before, [first, second])}", file=sys.stderr
    )
    print("Capturing resume-second…", file=sys.stderr)
    middle = len(calls.answered)
    second_transcript = await capture_second(second, url, cwd, session)
    print(
        f"  orbit answered {list_answered_tools(calls, middle, [first, second])}", file=sys.stderr
    )
    print(f"  model update shows {SECOND_MODEL}: {is_on_model(second_transcript, SECOND_MODEL)}")
    both = [first.token, second.token]
    save(RESUME[0], first_transcript, both)
    save(RESUME[1], second_transcript, both)


async def main(names: frozenset[str]) -> None:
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
    asyncio.run(main(frozenset(sys.argv[1:] or list_fixture_names())))
