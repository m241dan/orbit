import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import AgentLaunch, ContainerPlace
from orbit.agent.application.tasks import make_id
from orbit.agent.domain.agents import Agent
from orbit.agent.external.claude_cli import ClaudeCliRunner
from orbit.protocol import Event, Settings, TurnFinished, Usage
from tests.spawner_fakes import HereSpawner

FAKE_CLAUDE = Path(__file__).parents[2] / "tests" / "fake_claude.py"
SESSION_ID = "49782958-d074-475d-9aaa-54d462f567dc"
INIT = {
    "type": "system",
    "subtype": "init",
    "session_id": SESSION_ID,
    "model": "x",
    "mcp_servers": [{"name": "orbit", "status": "connected", "source": "dynamic"}],
}
SPOKE = {
    "type": "assistant",
    "message": {
        "id": "msg_1",
        "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": "Working."}],
        "usage": {"input_tokens": 10, "output_tokens": 5},
    },
    "session_id": SESSION_ID,
}
NEVER_STARTED = {
    "type": "result",
    "subtype": "error_during_execution",
    "is_error": True,
    "num_turns": 0,
    "duration_ms": 0,
    "session_id": SESSION_ID,
    "usage": {"input_tokens": 0, "output_tokens": 0},
}


def make_runner(tmp_path: Path, **scenario: Any) -> ClaudeCliRunner:
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps(scenario))
    return ClaudeCliRunner(
        command=(sys.executable, str(FAKE_CLAUDE), str(scenario_path)),
        endpoint=None,
        protocol="grpc",
        spawner=HereSpawner(),
        reconnect_waits=(0, 0),
    )


def make_launch() -> AgentLaunch:
    return AgentLaunch(
        Agent(id="agent-3", role="coder", task_id="7", token="s3cret"),
        "http://127.0.0.1:5555/mcp",
        "hi",
        Settings(),
        ".",
        "Plan.",
        ("x",),
        "workspace-1",
        process_tag=make_id(),
        place=ContainerPlace("c1", "."),
    )


async def collect(events: AsyncIterator[Event], seen: list[Event]) -> None:
    async for event in events:
        seen.append(event)


async def test_a_cli_crashing_after_an_unstarted_result_finishes_with_what_its_messages_reported(
    tmp_path: Path,
) -> None:
    stdout = [json.dumps(message) for message in (INIT, SPOKE, NEVER_STARTED)]
    runner = make_runner(tmp_path, stdout=stdout, stderr="Broken\n", exit=1)
    seen: list[Event] = []

    with pytest.raises(RuntimeError):
        await collect(runner.converse("t", make_launch()), seen)

    assert [event for event in seen if isinstance(event, TurnFinished)] == [
        TurnFinished(
            turn_id="t",
            agent_id="agent-3",
            reason="error",
            usage=Usage(input_tokens=10, output_tokens=5),
        )
    ]
