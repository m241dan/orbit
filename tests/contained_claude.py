"""Stand-in for the ``claude`` CLI inside a run's container, installed as
``/opt/orbit-tools/bin/claude`` beside ``claude-probe.json``, the host paths a run must not see.
Each run first reports what it sees as a ``probe: {...}`` message; then as the coder it gets its
task, writes ``agent-wrote.txt``, leaves ``sleep 600`` running and completes the task, as a reviewer
it completes its task with nothing found, and as the planner it only connects."""

import json
import os
import socket
import subprocess
import sys
import urllib.request
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

SESSION = "contained-session"
"""The id of the Claude session every run reports."""

WROTE = "agent-wrote.txt"
"""The file the coder writes in its working directory."""

SKIPPED = ("/proc", "/sys", "/dev")
"""The trees the search for ``orbit.db`` leaves out: the kernel's, not the container's files."""

CALL_WAIT = 900
"""Seconds an MCP call may take, ``complete_task``'s verification included."""


def emit(message: Mapping[str, Any]) -> None:
    print(json.dumps({**message, "session_id": SESSION}), flush=True)


def say(text: str) -> None:
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})


def walk_databases() -> list[str]:
    return [
        os.path.join(directory, "orbit.db")
        for directory, subdirectories, files in os.walk("/")
        if not directory.startswith(SKIPPED) and "orbit.db" in files
    ]


def can_write(directory: str) -> bool:
    probe = Path(directory) / ".orbit-probe"
    try:
        probe.write_text("probe\n")
    except OSError:
        return False
    probe.unlink()
    return True


def probe() -> dict[str, Any]:
    hidden = json.loads(Path(__file__).with_name("claude-probe.json").read_text())
    return {
        "host": socket.gethostname(),
        "uid": os.getuid(),
        "cwd": os.getcwd(),
        "visible": [path for path in hidden if os.path.exists(path)],
        "databases": walk_databases(),
        "writable": can_write(os.getcwd()),
    }


def read_option(args: list[str], name: str) -> str:
    return args[args.index(name) + 1]


def read_answers(reply: Any) -> Iterator[dict[str, Any]]:
    body = reply.read().decode()
    if not reply.headers.get("Content-Type", "").startswith("text/event-stream"):
        yield json.loads(body)
        return
    for line in body.splitlines():
        if line.startswith("data:") and line[5:].strip():
            yield json.loads(line[5:])


class Orbit:
    def __init__(self, url: str, headers: Mapping[str, str]) -> None:
        self.url = url
        self.headers = {
            **headers,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        self.next_id = 1

    def post(self, message: Mapping[str, Any]) -> Any:
        request = urllib.request.Request(self.url, json.dumps(message).encode(), self.headers)
        reply = urllib.request.urlopen(request, timeout=CALL_WAIT)
        if session := reply.headers.get("mcp-session-id"):
            self.headers["mcp-session-id"] = session
        return reply

    def ask(self, method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        asked = self.next_id
        self.next_id += 1
        reply = self.post({"jsonrpc": "2.0", "id": asked, "method": method, "params": params})
        answer = next(answer for answer in read_answers(reply) if answer.get("id") == asked)
        return dict(answer["result"])

    def connect(self) -> None:
        client = {"name": "contained-claude", "version": "1"}
        self.ask(
            "initialize",
            {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client},
        )
        self.post({"jsonrpc": "2.0", "method": "notifications/initialized"}).read()

    def call(self, tool: str, arguments: Mapping[str, Any]) -> str:
        """What orbit's ``tool`` answers called with ``arguments``, the call reported as the CLI
        reports one, its start before it's made."""
        call_id = f"call-{self.next_id}"
        use = {"type": "tool_use", "id": call_id, "name": f"mcp__orbit__{tool}", "input": arguments}
        emit({"type": "assistant", "message": {"content": [use]}})
        result = self.ask("tools/call", {"name": tool, "arguments": arguments})
        text = "\n".join(part.get("text", "") for part in result.get("content", []))
        done = {"type": "tool_result", "tool_use_id": call_id, "content": text}
        emit({"type": "user", "message": {"content": [done]}})
        return text


def work_as_coder(orbit: Orbit) -> None:
    orbit.call("get_task", {})
    Path(WROTE).write_text("written in the habitat\n")
    subprocess.run(["sh", "-c", "sleep 600 >/dev/null 2>&1 &"], check=True)
    orbit.call("complete_task", {"summary": f"Write {WROTE}"})


def main() -> int:
    args = sys.argv[1:]
    server = json.loads(read_option(args, "--mcp-config"))["mcpServers"]["orbit"]
    headers = {name: os.path.expandvars(value) for name, value in server["headers"].items()}
    tools = read_option(args, "--allowedTools").split(",")
    sys.stdin.read()
    emit(
        {
            "type": "system",
            "subtype": "init",
            "mcp_servers": [{"name": "orbit", "status": "connected"}],
        }
    )
    say("probe: " + json.dumps(probe()))
    orbit = Orbit(server["url"], headers)
    orbit.connect()
    if "mcp__orbit__run_check" in tools:
        work_as_coder(orbit)
    elif "mcp__orbit__get_task" in tools:
        orbit.call("get_task", {})
        orbit.call("complete_task", {"summary": "Nothing to report."})
    emit({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": ""})
    return 0


if __name__ == "__main__":
    sys.exit(main())
