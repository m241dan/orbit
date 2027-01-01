import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any, get_args

import pytest

from orbit.agent.application.ports import (
    AgentLaunch,
    ContainerPlace,
    KilledForMemory,
    ResumeFailed,
)
from orbit.agent.application.tasks import make_id
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.cgroup_memory import ProcessEnding
from orbit.agent.domain.claude_usage import KnownTotal
from orbit.agent.domain.mounts import AGENT_HOME
from orbit.agent.domain.runtimes import Failure
from orbit.agent.domain.tools import FETCH_PAGE, ORBIT_TOOLS, name_orbit_tools
from orbit.agent.domain.usage_limits import limit_hit
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.agent.external.claude_cli import (
    AGENT_RULES,
    ClaudeCliRunner,
    agent_telemetry_env,
    build_claude_home_files,
    orbit_tool_name,
    tool_rules,
    translate,
)
from orbit.agent.external.cli_turns import Crashed
from orbit.agent.external.container_spawner import ContainerSpawner
from orbit.protocol import (
    AGENT_FAILED,
    PLAN_TASK,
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
from tests.process_checks import wait_until_gone
from tests.runtime_fakes import FakeHabitatRuntime
from tests.spawner_fakes import HereSpawner, RecordingSpawner
from tests.waiting import eventually

FAKE_CLAUDE = Path(__file__).parent / "fake_claude.py"
SESSION_ID = "49782958-d074-475d-9aaa-54d462f567dc"

INIT = {
    "type": "system",
    "subtype": "init",
    "session_id": SESSION_ID,
    "model": "x",
    "mcp_servers": [{"name": "orbit", "status": "connected", "source": "dynamic"}],
}
TOOL_USE = {
    "type": "assistant",
    "message": {
        "content": [
            {
                "type": "tool_use",
                "id": "toolu_1",
                "name": "Read",
                "input": {"file_path": "/repo/.python-version"},
            }
        ]
    },
    "session_id": SESSION_ID,
}
RATE_LIMIT = {"type": "rate_limit_event", "session_id": SESSION_ID}
TOOL_RESULT = {
    "type": "user",
    "message": {
        "content": [{"tool_use_id": "toolu_1", "type": "tool_result", "content": "1\t3.13\n"}]
    },
    "session_id": SESSION_ID,
}
TEXT = {
    "type": "assistant",
    "message": {"content": [{"type": "text", "text": "3.13"}]},
    "session_id": SESSION_ID,
}
RESULT = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "3.13",
    "session_id": SESSION_ID,
}
TRANSCRIPT: list[dict[str, Any]] = [INIT, TOOL_USE, RATE_LIMIT, TOOL_RESULT, TEXT, RESULT]


def test_translate_assistant_text_and_tool_use() -> None:
    message = {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "text", "text": "Let me look."},
                {"type": "text", "text": ""},
                {"type": "tool_use", "id": "toolu_1", "name": "Read", "input": {"a": 1}},
            ]
        },
    }
    assert translate("t", message) == [
        AssistantMessage(turn_id="t", text="Let me look."),
        ToolCallStarted(turn_id="t", call_id="toolu_1", name="Read", arguments={"a": 1}),
    ]


def test_translate_thinking_is_reasoning_in_stream_order() -> None:
    message = {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "thinking", "thinking": "Let me check the tests", "signature": "s"},
                {"type": "text", "text": "Done."},
                {"type": "tool_use", "id": "toolu_1", "name": "Read", "input": {"a": 1}},
            ]
        },
    }
    assert translate("t", message) == [
        ReasoningMessage(turn_id="t", text="Let me check the tests"),
        AssistantMessage(turn_id="t", text="Done."),
        ToolCallStarted(turn_id="t", call_id="toolu_1", name="Read", arguments={"a": 1}),
    ]


def test_translate_ignores_empty_and_redacted_thinking() -> None:
    message = {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "thinking", "thinking": " \n", "signature": "s"},
                {"type": "redacted_thinking", "data": "opaque"},
            ]
        },
    }
    assert translate("t", message) == []


def test_translate_tool_results() -> None:
    message = {
        "type": "user",
        "message": {
            "content": [
                {"type": "tool_result", "tool_use_id": "a", "content": "plain"},
                {
                    "type": "tool_result",
                    "tool_use_id": "b",
                    "content": [
                        {"type": "text", "text": "line 1"},
                        {"type": "image", "source": {}},
                        {"type": "text", "text": "line 2"},
                    ],
                    "is_error": True,
                },
                {"type": "text", "text": "not a tool result"},
            ]
        },
    }
    assert translate("t", message) == [
        ToolCallFinished(turn_id="t", call_id="a", output="plain"),
        ToolCallFinished(turn_id="t", call_id="b", output="line 1\nline 2", is_error=True),
    ]


def test_translate_ignores_plain_user_text() -> None:
    assert translate("t", {"type": "user", "message": {"content": "replayed prompt"}}) == []


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (RESULT, [TurnFinished(turn_id="t", reason="completed")]),
        (
            {"type": "result", "subtype": "error_max_turns", "is_error": True},
            [TurnFinished(turn_id="t", reason="max_steps")],
        ),
        (
            {"type": "result", "subtype": "success", "is_error": True, "result": "Bad key"},
            [
                ErrorOccurred(turn_id="t", code=AGENT_FAILED, message="Bad key"),
                TurnFinished(turn_id="t", reason="error"),
            ],
        ),
        (
            {"type": "result", "subtype": "error_during_execution", "is_error": True},
            [
                ErrorOccurred(turn_id="t", code=AGENT_FAILED, message="error_during_execution"),
                TurnFinished(turn_id="t", reason="error"),
            ],
        ),
    ],
)
def test_translate_result(result: dict[str, Any], expected: list[Event]) -> None:
    assert translate("t", result) == expected


NEVER_STARTED = {
    "type": "result",
    "subtype": "error_during_execution",
    "is_error": True,
    "num_turns": 0,
    "duration_ms": 0,
    "session_id": "saved-7",
    "usage": {"input_tokens": 0, "output_tokens": 0},
}


def test_a_result_saying_the_cli_never_started_the_turn_translates_to_nothing() -> None:
    assert translate("t", NEVER_STARTED) == []


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"result": "Invalid API key"}, "Invalid API key"),
        ({"num_turns": 1}, "error_during_execution"),
    ],
)
def test_an_error_result_with_a_reason_or_a_turn_still_fails_the_turn(
    update: dict[str, Any], message: str
) -> None:
    events = translate("t", {**NEVER_STARTED, **update})
    assert events[0] == ErrorOccurred(turn_id="t", code=AGENT_FAILED, message=message)
    assert isinstance(events[-1], TurnFinished)
    assert events[-1].reason == "error"


def test_translate_result_carries_the_turns_usage_and_cost() -> None:
    result = {
        **RESULT,
        "usage": {
            "input_tokens": 10,
            "output_tokens": 20,
            "cache_creation_input_tokens": 30,
            "cache_read_input_tokens": 40,
            "server_tool_use": {"web_search_requests": 0},
        },
        "total_cost_usd": 0.84,
        "num_turns": 3,
        "duration_ms": 1500,
    }
    usage = Usage(
        input_tokens=10,
        output_tokens=20,
        cache_creation_input_tokens=30,
        cache_read_input_tokens=40,
        cost_usd=0.84,
        turns=3,
        duration_ms=1500,
    )
    assert translate("t", result) == [TurnFinished(turn_id="t", reason="completed", usage=usage)]
    failed = {"type": "result", "subtype": "error_max_turns", "is_error": True, "num_turns": 9}
    assert translate("t", failed) == [
        TurnFinished(turn_id="t", reason="max_steps", usage=Usage(turns=9))
    ]
    errored = {"type": "result", "subtype": "x", "is_error": True, "total_cost_usd": 0.5}
    assert translate("t", errored)[-1] == TurnFinished(
        turn_id="t", reason="error", usage=Usage(cost_usd=0.5)
    )


@pytest.mark.parametrize("message", [INIT, RATE_LIMIT, {"type": "something_new"}])
def test_translate_ignores_other_messages(message: dict[str, Any]) -> None:
    assert translate("t", message) == []


@pytest.mark.parametrize(
    "message",
    [
        {"type": "assistant", "message": {}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "toolu_1"}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result"}]}},
        {"type": "user", "message": {"content": None}},
        {"type": "result", "is_error": True},
    ],
)
def test_translate_rejects_messages_missing_what_they_should_hold(
    message: dict[str, Any],
) -> None:
    with pytest.raises(RuntimeError, match=r"^Unexpected output from claude: \{") as raised:
        translate("t", message)
    assert json.dumps(message)[:40] in str(raised.value)


def make_runner(
    tmp_path: Path, endpoint: str | None = None, **scenario: Any
) -> tuple[ClaudeCliRunner, Path]:
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps(scenario))
    command = (sys.executable, str(FAKE_CLAUDE), str(scenario_path))
    runner = ClaudeCliRunner(
        command=command,
        endpoint=endpoint,
        protocol="grpc",
        spawner=HereSpawner(),
        reconnect_waits=(0, 0),
    )
    return runner, scenario_path


def calls(scenario_path: Path) -> list[dict[str, Any]]:
    lines = Path(f"{scenario_path}.calls").read_text().splitlines()
    return [json.loads(line) for line in lines]


def lines(*messages: dict[str, Any]) -> list[str]:
    return [json.dumps(m) for m in messages]


AGENT = Agent(id="agent-3", role="coder", task_id="7", token="s3cret")
URL = "http://127.0.0.1:5555/mcp"
WORKSPACE_ID = "workspace-1"
STREAM = ["-p", "--output-format", "stream-json", "--verbose"]


async def run(
    runner: ClaudeCliRunner, prompt: str, settings: Settings | None = None
) -> list[Event]:
    launch = AgentLaunch(
        AGENT,
        URL,
        prompt,
        settings or Settings(),
        ".",
        "Plan.",
        ("x",),
        WORKSPACE_ID,
        process_tag=make_id(),
        place=ContainerPlace("c1", "."),
    )
    return [e async for e in runner.converse("t", launch)]


def own_args(call: dict[str, Any]) -> list[str]:
    argv: list[str] = call["argv"]
    return argv[: argv.index("--mcp-config")]


async def test_runner_streams_a_turn(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(*TRANSCRIPT))
    events = await run(runner, "--what version?")

    assert events == [
        TurnStarted(turn_id="t", agent_id="agent-3"),
        ToolCallStarted(
            turn_id="t",
            agent_id="agent-3",
            call_id="toolu_1",
            name="Read",
            arguments={"file_path": "/repo/.python-version"},
        ),
        ToolCallFinished(turn_id="t", agent_id="agent-3", call_id="toolu_1", output="1\t3.13\n"),
        AssistantMessage(turn_id="t", agent_id="agent-3", text="3.13"),
        TurnFinished(turn_id="t", agent_id="agent-3", reason="completed"),
    ]
    [call] = calls(scenario)
    assert own_args(call) == STREAM
    assert call["stdin"] == "--what version?"


@pytest.mark.parametrize(
    ("settings", "extra_args"),
    [
        (Settings(), []),
        (Settings(model="opus"), ["--model", "opus"]),
        (Settings(workspace_level="none", web=False), ["--tools", ""]),
        (Settings(workspace_level="none"), ["--tools", "WebSearch,WebFetch"]),
        (Settings(workspace_level="write"), ["--permission-mode", "acceptEdits"]),
        (Settings(workspace_level="shell"), ["--permission-mode", "bypassPermissions"]),
        (Settings(tool_access="off"), ["--tools", ""]),
        (Settings(tool_access="full"), ["--permission-mode", "bypassPermissions"]),
        (Settings(effort="high"), ["--effort", "high"]),
        (
            Settings(model="claude-sonnet-5-5", workspace_level="shell"),
            ["--model", "claude-sonnet-5-5", "--permission-mode", "bypassPermissions"],
        ),
        (
            Settings(model="opus", workspace_level="none", web=False, effort="max"),
            ["--model", "opus", "--effort", "max", "--tools", ""],
        ),
    ],
)
async def test_runner_passes_settings_as_flags(
    tmp_path: Path, settings: Settings, extra_args: list[str]
) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(RESULT))
    await run(runner, "hi", settings)
    [call] = calls(scenario)
    assert own_args(call) == [*STREAM, *extra_args]


async def test_the_cli_carries_its_launchs_process_tag(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(RESULT))
    launch = replace(LAUNCH, process_tag="tag-9")
    _ = [event async for event in runner.converse("t", launch)]
    [call] = calls(scenario)
    assert call["tags"][-1] == "tag-9"


async def test_runner_resumes_session_on_next_turn(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(*TRANSCRIPT))
    await run(runner, "first")
    await run(runner, "second", Settings(model="opus"))

    first, second = calls(scenario)
    assert "--resume" not in first["argv"]
    assert own_args(second)[-4:] == ["--model", "opus", "--resume", SESSION_ID]


async def test_runner_does_not_resume_without_session_id(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines({"type": "result", "subtype": "success"}))
    await run(runner, "first")
    await run(runner, "second")

    assert all("--resume" not in call["argv"] for call in calls(scenario))


async def test_a_conversation_set_for_an_agent_is_resumed_on_its_first_turn(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(*TRANSCRIPT))
    runner.set_conversation("agent-3", "saved-7")
    assert runner.conversation("agent-3") == "saved-7"
    await run(runner, "Carry on.")
    [call] = calls(scenario)
    assert own_args(call)[-2:] == ["--resume", "saved-7"]
    assert runner.conversation("agent-3") == SESSION_ID


async def test_the_conversation_is_known_after_a_turn_and_can_be_dropped(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(*TRANSCRIPT))
    assert runner.conversation("agent-3") is None
    await run(runner, "first")
    assert runner.conversation("agent-3") == SESSION_ID
    runner.set_conversation("agent-3", None)
    runner.set_conversation("agent-3", None)
    await run(runner, "second")
    assert all("--resume" not in call["argv"] for call in calls(scenario))


async def test_a_resumed_turn_failing_before_the_cli_reports_its_session_fails_to_resume(
    tmp_path: Path,
) -> None:
    stderr = "No conversation found with session ID: saved-7\n"
    runner, _ = make_runner(tmp_path, stderr=stderr, exit=1)
    runner.set_conversation("agent-3", "saved-7")
    with pytest.raises(ResumeFailed, match=r"^No conversation found with session ID: saved-7$"):
        await run(runner, "Carry on.")


async def test_a_resumed_turn_the_cli_reports_it_never_started_fails_to_resume_with_its_stderr(
    tmp_path: Path,
) -> None:
    stderr = "No conversation found with session ID: saved-7\n"
    runner, _ = make_runner(tmp_path, stdout=lines(NEVER_STARTED), stderr=stderr, exit=1)
    runner.set_conversation("agent-3", "saved-7")
    with pytest.raises(ResumeFailed, match=r"^No conversation found with session ID: saved-7$"):
        await run(runner, "Carry on.")


async def test_a_new_turn_the_cli_reports_it_never_started_fails_with_its_stderr(
    tmp_path: Path,
) -> None:
    never_started = {**NEVER_STARTED, "session_id": "ghost-1"}
    runner, _ = make_runner(tmp_path, stdout=lines(never_started), stderr="Broken\n", exit=1)
    with pytest.raises(RuntimeError, match=r"^Broken$") as raised:
        await run(runner, "hi")
    assert not isinstance(raised.value, ResumeFailed)
    assert runner.conversation("agent-3") is None


async def test_a_resumed_turn_failing_after_the_cli_reports_its_session_just_fails(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, stdout=lines(INIT), stderr="Invalid API key\n", exit=1)
    runner.set_conversation("agent-3", "saved-7")
    with pytest.raises(RuntimeError, match=r"^Invalid API key$") as raised:
        await run(runner, "Carry on.")
    assert not isinstance(raised.value, ResumeFailed)


async def test_a_new_turn_failing_is_not_a_failure_to_resume(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, exit=3)
    with pytest.raises(RuntimeError) as raised:
        await run(runner, "hi")
    assert not isinstance(raised.value, ResumeFailed)


async def test_a_resumed_turn_whose_cli_cannot_start_is_not_a_failure_to_resume(
    tmp_path: Path,
) -> None:
    runner = ClaudeCliRunner(command=(str(tmp_path / "no-such-claude"),), spawner=HereSpawner())
    runner.set_conversation("agent-3", "saved-7")
    with pytest.raises(RuntimeError, match=r"Could not start .*no-such-claude") as raised:
        await run(runner, "Carry on.")
    assert not isinstance(raised.value, ResumeFailed)
    assert runner.conversation("agent-3") == "saved-7"


async def test_a_resumed_turn_with_unexpected_output_is_not_a_failure_to_resume(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, stdout=["Error: something odd"])
    runner.set_conversation("agent-3", "saved-7")
    with pytest.raises(RuntimeError, match="Unexpected output from claude") as raised:
        await run(runner, "Carry on.")
    assert not isinstance(raised.value, ResumeFailed)


PROMPT_OVER_A_PIPES_BUFFER = "x" * (4 * 1024 * 1024)


async def test_an_agent_whose_cli_exits_before_reading_its_prompt_crashes_with_its_stderr(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, exit_at_once=True, stderr="error: unknown option\n", exit=1)
    launch = AgentLaunch(
        AGENT,
        URL,
        PROMPT_OVER_A_PIPES_BUFFER,
        Settings(),
        ".",
        "Write code.",
        TOOLS,
        WORKSPACE_ID,
        process_tag=make_id(),
        place=ContainerPlace("c1", "."),
    )
    with pytest.raises(RuntimeError, match=r"^error: unknown option$"):
        [e async for e in runner.run_agent(launch)]


async def test_a_resumed_turn_whose_cli_exits_before_reading_its_prompt_fails_to_resume(
    tmp_path: Path,
) -> None:
    stderr = "No conversation found with session ID: saved-7\n"
    runner, _ = make_runner(tmp_path, exit_at_once=True, stderr=stderr, exit=1)
    runner.set_conversation("agent-3", "saved-7")
    with pytest.raises(ResumeFailed, match=r"^No conversation found with session ID: saved-7$"):
        await run(runner, PROMPT_OVER_A_PIPES_BUFFER)


async def test_runner_skips_blank_lines(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, stdout=["", *lines(TEXT), "  ", *lines(RESULT)])
    events = await run(runner, "hi")
    assert events[-1] == TurnFinished(turn_id="t", agent_id="agent-3", reason="completed")


async def test_runner_reports_crash_with_stderr(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, stdout=lines(INIT), stderr="Invalid API key\n", exit=1)
    with pytest.raises(RuntimeError, match=r"^Invalid API key$"):
        await run(runner, "hi")


async def test_runner_reports_crash_without_stderr(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, exit=3)
    with pytest.raises(RuntimeError, match="claude exited with status 3"):
        await run(runner, "hi")


def contained_runner(tmp_path: Path, ending: ProcessEnding, **scenario: Any) -> ClaudeCliRunner:
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps(scenario))
    command = (sys.executable, str(FAKE_CLAUDE), str(scenario_path))
    spawner = ContainerSpawner(FakeHabitatRuntime(ending=ending))
    return ClaudeCliRunner(command=command, spawner=spawner)


@pytest.mark.parametrize(
    ("ending", "raised"), [("killed_for_memory", KilledForMemory), ("exited", Crashed)]
)
async def test_an_agent_killed_for_memory_raises_killed_for_memory_and_a_plain_137_crashes(
    tmp_path: Path, ending: ProcessEnding, raised: type[Exception]
) -> None:
    runner = contained_runner(tmp_path, ending, stdout=lines(INIT), exit=137)

    with pytest.raises(raised):
        await run_agent(runner)


async def test_an_agent_killed_for_memory_is_resumed_from_the_session_it_reported(
    tmp_path: Path,
) -> None:
    runner = contained_runner(tmp_path, "killed_for_memory", stdout=lines(INIT), exit=137)
    with pytest.raises(KilledForMemory):
        await run_agent(runner)

    with pytest.raises(KilledForMemory):
        await resume_agent(runner, "You were restarted.")

    first, resumed = calls(tmp_path / "scenario.json")
    assert "--resume" not in first["argv"]
    assert own_args(resumed)[-2:] == ["--resume", SESSION_ID]


@pytest.mark.parametrize(
    ("ending", "raised"), [("killed_for_memory", KilledForMemory), ("exited", ResumeFailed)]
)
async def test_a_resumed_turn_killed_for_memory_is_no_failure_to_resume(
    tmp_path: Path, ending: ProcessEnding, raised: type[Exception]
) -> None:
    runner = contained_runner(tmp_path, ending, exit=137)
    runner.set_conversation("agent-3", "saved-7")

    with pytest.raises(raised, match=r"^claude (was killed for memory|exited with status 137)$"):
        await converse(runner, "Carry on.")


async def test_a_resumed_agent_killed_for_memory_again_raises_killed_for_memory(
    tmp_path: Path,
) -> None:
    runner = contained_runner(tmp_path, "killed_for_memory", exit=137)
    runner.set_conversation("agent-3", "saved-7")

    with pytest.raises(KilledForMemory):
        await resume_agent(runner, "You were restarted.")


INVALID_UTF8 = "\udcff\udcfe"


async def test_a_crash_whose_stderr_is_not_utf8_reports_it_with_replacements(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, stderr=f"Bad {INVALID_UTF8} key\n", exit=1)
    with pytest.raises(RuntimeError, match=r"^Bad \ufffd\ufffd key$"):
        await run(runner, "hi")


async def test_a_resumed_turn_whose_stderr_is_not_utf8_fails_to_resume(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, stderr=f"No conversation {INVALID_UTF8}\n", exit=1)
    runner.set_conversation("agent-3", "saved-7")
    with pytest.raises(ResumeFailed, match=r"^No conversation \ufffd\ufffd$"):
        await run(runner, "Carry on.")


async def test_a_resumed_turn_whose_cli_exits_at_once_with_non_utf8_stderr_fails_to_resume(
    tmp_path: Path,
) -> None:
    stderr = f"No conversation {INVALID_UTF8}\n"
    runner, _ = make_runner(tmp_path, exit_at_once=True, stderr=stderr, exit=1)
    runner.set_conversation("agent-3", "saved-7")
    with pytest.raises(ResumeFailed, match=r"^No conversation \ufffd\ufffd$"):
        await run(runner, "Carry on.")


async def test_a_crash_with_invalid_bytes_around_a_usage_limit_still_says_so(
    tmp_path: Path,
) -> None:
    stderr = f"{INVALID_UTF8}You've hit your session limit{INVALID_UTF8}\n"
    runner, _ = make_runner(tmp_path, stdout=lines(INIT), stderr=stderr, exit=1)
    with pytest.raises(RuntimeError) as raised:
        await run(runner, "hi")
    assert "You've hit your session limit" in str(raised.value)
    assert limit_hit(str(raised.value))


async def test_a_stream_message_missing_its_content_fails_as_unexpected_output(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, stdout=lines(INIT, {"type": "assistant", "message": {}}))
    with pytest.raises(RuntimeError, match=r"^Unexpected output from claude: .*assistant"):
        await run(runner, "hi")


async def test_a_resumed_turn_whose_output_is_not_utf8_still_fails_to_resume(
    tmp_path: Path,
) -> None:
    text = {"type": "assistant", "message": {"content": [{"type": "text", "text": "x"}]}}
    line = json.dumps(text).replace('"x"', f'"{INVALID_UTF8}"')
    runner, _ = make_runner(tmp_path, stdout=[line], exit=1)
    runner.set_conversation("agent-3", "saved-7")
    with pytest.raises(ResumeFailed, match=r"^claude exited with status 1$"):
        await run(runner, "Carry on.")


async def test_runner_rejects_non_json_output(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, stdout=["Error: something odd"])
    with pytest.raises(RuntimeError, match="Unexpected output from claude: Error: something odd"):
        await run(runner, "hi")


async def test_runner_reports_missing_cli(tmp_path: Path) -> None:
    runner = ClaudeCliRunner(command=(str(tmp_path / "no-such-claude"),), spawner=HereSpawner())
    with pytest.raises(RuntimeError) as raised:
        await run(runner, "hi")
    assert str(raised.value) == (
        f"Could not start {str(tmp_path / 'no-such-claude')!r}: no such program. "
        "Is the Claude CLI (claude) in the habitat's tools image ([habitats] tools_image)?"
    )


def spawning_launch(cwd: Path, place: ContainerPlace | None = None) -> AgentLaunch:
    housed = place or ContainerPlace("c1", str(cwd))
    return replace(LAUNCH, prompt="hi", cwd=str(cwd), process_tag="tag-9", place=housed)


async def test_an_agent_run_hands_the_spawner_its_command_place_cwd_env_and_tag(
    tmp_path: Path,
) -> None:
    spawner = RecordingSpawner()
    runner = ClaudeCliRunner(command=("claude-x",), spawner=spawner)
    launch = spawning_launch(tmp_path)
    with pytest.raises(RuntimeError, match=r"^Could not start 'claude-x'"):
        [e async for e in runner.run_agent(launch)]
    [spawn] = spawner.spawns
    assert spawn.command[:5] == ("claude-x", *STREAM)
    assert spawn.place == ContainerPlace("c1", str(tmp_path))
    options = spawn.options
    assert (options.cwd, options.process_tag, options.memory_watch) == (
        str(tmp_path),
        "tag-9",
        "watched",
    )
    assert options.env == runner.env(launch)


async def test_a_conversation_turn_hands_the_spawner_its_command_place_cwd_env_and_tag(
    tmp_path: Path,
) -> None:
    spawner = RecordingSpawner()
    runner = ClaudeCliRunner(command=("claude-x",), spawner=spawner)
    launch = spawning_launch(tmp_path)
    with pytest.raises(RuntimeError, match=r"^Could not start 'claude-x'"):
        [e async for e in runner.converse("t", launch)]
    [spawn] = spawner.spawns
    assert spawn.command[:5] == ("claude-x", *STREAM)
    assert spawn.place == ContainerPlace("c1", str(tmp_path))
    options = spawn.options
    assert (options.cwd, options.process_tag, options.memory_watch) == (
        str(tmp_path),
        "tag-9",
        "watched",
    )
    assert options.env == runner.env(launch)


async def test_a_launch_in_a_container_hands_the_spawner_that_place(tmp_path: Path) -> None:
    spawner = RecordingSpawner()
    runner = ClaudeCliRunner(command=("claude-x",), spawner=spawner)
    place = ContainerPlace("c1", "/work/repo")
    with pytest.raises(RuntimeError):
        [e async for e in runner.converse("t", spawning_launch(tmp_path, place))]
    assert [spawn.place for spawn in spawner.spawns] == [place]


async def test_runner_reports_a_missing_directory_not_a_missing_cli(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path)
    missing = tmp_path / "gone"
    launch = AgentLaunch(
        AGENT,
        URL,
        "hi",
        Settings(),
        str(missing),
        "Plan.",
        ("x",),
        WORKSPACE_ID,
        process_tag=make_id(),
        place=ContainerPlace("c1", str(missing)),
    )
    with pytest.raises(RuntimeError) as raised:
        [e async for e in runner.converse("t", launch)]
    assert str(raised.value) == (
        f"Could not start {sys.executable!r}: there's no directory {missing} to run it in."
    )


async def test_runner_reports_a_cli_it_may_not_run(tmp_path: Path) -> None:
    script = tmp_path / "claude"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o644)
    runner = ClaudeCliRunner(command=(str(script),), spawner=HereSpawner())
    with pytest.raises(RuntimeError) as raised:
        await run(runner, "hi")
    assert str(raised.value) == f"Could not start {str(script)!r} in .: Permission denied."


async def test_cancel_kills_the_cli_process(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(INIT), hang=True)
    turn = asyncio.create_task(run(runner, "hi"))
    recorded = Path(f"{scenario}.calls")
    await eventually(lambda: recorded.exists() and recorded.read_text().endswith("\n"))
    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await turn
    [call] = calls(scenario)
    with pytest.raises(ProcessLookupError):
        os.kill(call["pid"], 0)


async def test_cancel_stops_what_the_cli_started(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(INIT), hang=True, spawn=True)
    turn = asyncio.create_task(run(runner, "hi"))
    recorded = Path(f"{scenario}.calls")
    await eventually(lambda: recorded.exists() and recorded.read_text().endswith("\n"))
    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await turn
    [call] = calls(scenario)
    await wait_until_gone(call["child"])


async def test_cancel_stops_what_the_cli_left_holding_its_output(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(INIT), spawn=True)
    turn = asyncio.create_task(run(runner, "hi"))
    recorded = Path(f"{scenario}.calls")
    await eventually(lambda: recorded.exists() and recorded.read_text().endswith("\n"))
    [call] = calls(scenario)
    await wait_until_gone(call["pid"])
    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(turn, timeout=5)
    await wait_until_gone(call["child"])


TOOLS = ("get_task", "complete_task")


def init(status: str | None) -> dict[str, Any]:
    servers = [] if status is None else [{"name": "orbit", "status": status, "source": "dynamic"}]
    return {**INIT, "mcp_servers": servers}


async def run_agent(
    runner: ClaudeCliRunner,
    settings: Settings | None = None,
    cwd: str = ".",
    tools: tuple[str, ...] = TOOLS,
) -> list[Event]:
    launch = AgentLaunch(
        AGENT,
        URL,
        "You are agent-3.",
        settings or Settings(),
        cwd,
        "Write code.",
        tools,
        WORKSPACE_ID,
        process_tag=make_id(),
        place=ContainerPlace("c1", cwd),
    )
    return [e async for e in runner.run_agent(launch)]


async def test_an_agent_runs_connected_to_orbit(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), TEXT, RESULT))
    events = await run_agent(runner, Settings(model="opus"))

    assert events == [
        TurnStarted(turn_id="agent-3", agent_id="agent-3"),
        AssistantMessage(turn_id="agent-3", text="3.13", agent_id="agent-3"),
        TurnFinished(turn_id="agent-3", reason="completed", agent_id="agent-3"),
    ]
    [call] = calls(scenario)
    assert call["stdin"] == "You are agent-3."
    argv = call["argv"]
    assert argv[:6] == ["-p", "--output-format", "stream-json", "--verbose", "--model", "opus"]
    config = json.loads(argv[argv.index("--mcp-config") + 1])
    assert config == {
        "mcpServers": {
            "orbit": {
                "type": "http",
                "url": URL,
                "headers": {"Authorization": "Bearer ${ORBIT_AGENT_TOKEN}"},
                "timeout": 1800000,
            }
        }
    }
    assert "--strict-mcp-config" in argv
    allowed = "mcp__orbit__get_task,mcp__orbit__complete_task,Read,Glob,Grep,WebSearch"
    assert argv[argv.index("--allowedTools") + 1] == allowed
    assert argv[argv.index("--append-system-prompt") + 1] == f"{AGENT_RULES}\n\nWrite code."
    assert "--resume" not in argv


async def test_the_token_travels_in_the_environment_not_the_arguments(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner)
    [call] = calls(scenario)
    assert not any("s3cret" in arg for arg in call["argv"])
    assert call["env"]["ORBIT_AGENT_TOKEN"] == "s3cret"
    assert call["env"]["ENABLE_TOOL_SEARCH"] == "false"
    assert call["env"]["MCP_TOOL_TIMEOUT"] == "1800000"


async def test_agents_start_without_the_users_auto_memory(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner)
    [call] = calls(scenario)
    assert call["env"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"


async def test_restricted_agents_can_read_and_search_but_not_run_or_write(tmp_path: Path) -> None:
    (tmp_path / "tree").mkdir()
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, Settings(tool_access="restricted"), cwd=str(tmp_path / "tree"))
    [call] = calls(scenario)
    argv = call["argv"]
    assert "--restricted" in argv
    assert argv[argv.index("--allowedTools") + 1].endswith(",Read,Glob,Grep,WebSearch")
    assert argv[argv.index("--disallowedTools") + 1].endswith(",Edit,Write,NotebookEdit")
    assert argv[argv.index("--add-dir") + 1] == str(tmp_path / "tree")
    assert call["env"]["CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD"] == "1"


async def test_restricted_agents_name_their_tree_by_its_full_path(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, cwd=".")
    argv = calls(scenario)[0]["argv"]
    assert argv[argv.index("--add-dir") + 1] == os.path.abspath(".")


@pytest.mark.parametrize("level", ["none", "shell"])
async def test_only_read_and_write_agents_get_the_restricted_flags(
    tmp_path: Path, level: WorkspaceLevel
) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, Settings(workspace_level=level))
    argv = calls(scenario)[0]["argv"]
    assert not {"--restricted", "--add-dir"} & set(argv)
    assert "Read" not in argv[argv.index("--allowedTools") + 1]
    assert "Edit" not in argv[argv.index("--disallowedTools") + 1]


async def test_write_agents_can_edit_their_tree_but_not_run_commands(tmp_path: Path) -> None:
    (tmp_path / "tree").mkdir()
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, Settings(workspace_level="write"), cwd=str(tmp_path / "tree"))
    argv = calls(scenario)[0]["argv"]
    assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
    assert "--restricted" in argv
    assert argv[argv.index("--add-dir") + 1] == str(tmp_path / "tree")
    allowed = argv[argv.index("--allowedTools") + 1]
    assert allowed.endswith(",Read,Glob,Grep,Edit,Write,NotebookEdit,WebSearch")
    assert argv[argv.index("--disallowedTools") + 1].endswith(",Bash,PowerShell,Monitor")


async def test_a_habitat_builders_launch_allows_edits_and_denies_running_commands(
    tmp_path: Path,
) -> None:
    (tmp_path / "copy").mkdir()
    builder = read_built_in_roles()["habitat-builder"]
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, builder.settings, str(tmp_path / "copy"), builder.granted_tools)
    argv = calls(scenario)[0]["argv"]
    assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
    allowed = argv[argv.index("--allowedTools") + 1].split(",")
    denied = argv[argv.index("--disallowedTools") + 1].split(",")
    assert {"Read", "Edit", "Write", "mcp__orbit__propose_habitat"} <= set(allowed)
    assert {"Bash", "PowerShell", "Monitor"} <= set(denied)


ORBIT_ALLOWED = ("mcp__orbit__get_task", "mcp__orbit__complete_task")

ORBIT_DENIED = (
    "mcp__orbit__run_check",
    "mcp__orbit__check_my_work",
    "mcp__orbit__report_progress",
    "mcp__orbit__give_up",
    "mcp__orbit__suggest_task",
    "mcp__orbit__report_finding",
    "mcp__orbit__dismiss_finding",
    "mcp__orbit__verify_finding",
    "mcp__orbit__attach_proof",
    "mcp__orbit__cannot_prove",
    "mcp__orbit__repair_proof",
    "mcp__orbit__refer_appeal",
    "mcp__orbit__propose_task",
    "mcp__orbit__propose_paired_task",
    "mcp__orbit__revise_contract",
    "mcp__orbit__answer_appeal",
    "mcp__orbit__consult",
    "mcp__orbit__save_report",
    "mcp__orbit__list_reports",
    "mcp__orbit__read_report",
    "mcp__orbit__list_drafts",
    "mcp__orbit__read_draft",
    "mcp__orbit__edit_draft",
    "mcp__orbit__remove_draft",
    "mcp__orbit__move_draft",
    "mcp__orbit__finish_goal",
    "mcp__orbit__list_tasks",
    "mcp__orbit__read_task",
    "mcp__orbit__list_findings",
    "mcp__orbit__read_skill",
    "mcp__orbit__propose_habitat",
    "mcp__orbit__needs_habitat",
    "mcp__orbit__appeal_spec",
    "mcp__orbit__fetch_page",
    "mcp__orbit__send_to_peer",
    "mcp__orbit__check_peer",
    "mcp__orbit__request_contract_change",
    "mcp__orbit__propose_scenario",
    "mcp__orbit__save_scenario",
    "mcp__orbit__list_scenarios",
    "mcp__orbit__read_scenario",
    "mcp__orbit__judge_scenario",
    "mcp__orbit__run_background_tests",
    "mcp__orbit__run_command",
)

READING = ("Read", "Glob", "Grep")
WRITING = ("Edit", "Write", "NotebookEdit")
RUNNING = ("Bash", "PowerShell", "Monitor")
WEB = ("WebSearch", "WebFetch")


@pytest.mark.parametrize(
    ("level", "web", "allowed", "denied"),
    [
        ("none", True, WEB, ()),
        ("none", False, (), WEB),
        ("read", True, (*READING, "WebSearch"), WRITING),
        ("read", False, READING, (*WRITING, *WEB)),
        ("write", True, (*READING, *WRITING, "WebSearch"), RUNNING),
        ("write", False, (*READING, *WRITING), (*RUNNING, *WEB)),
        ("shell", True, (), ()),
        ("shell", False, (), WEB),
    ],
)
def test_tool_rules_allow_and_deny_what_each_level_and_web_access_say(
    level: WorkspaceLevel, web: bool, allowed: tuple[str, ...], denied: tuple[str, ...]
) -> None:
    rules = tool_rules(Settings(workspace_level=level, web=web), ("get_task", "complete_task"))
    assert rules.allowed == (*ORBIT_ALLOWED, *allowed)
    assert rules.denied == (*ORBIT_DENIED, *denied)


def test_tool_rules_for_every_orbit_tool_deny_only_what_the_level_denies_and_web_fetch() -> None:
    every = ORBIT_TOOLS
    assert tool_rules(Settings(workspace_level="shell"), every).denied == ("WebFetch",)
    assert tool_rules(Settings(workspace_level="read"), every).denied == (*WRITING, "WebFetch")


@pytest.mark.parametrize(
    ("level", "web", "allowed", "denied"),
    [
        ("none", True, ("WebSearch",), ("WebFetch",)),
        ("none", False, (), WEB),
        ("read", True, (*READING, "WebSearch"), (*WRITING, "WebFetch")),
        ("read", False, READING, (*WRITING, *WEB)),
        ("write", True, (*READING, *WRITING, "WebSearch"), (*RUNNING, "WebFetch")),
        ("shell", True, (), ("WebFetch",)),
        ("shell", False, (), WEB),
    ],
)
def test_tool_rules_with_fetch_page_granted_deny_web_fetch_at_every_level(
    level: WorkspaceLevel, web: bool, allowed: tuple[str, ...], denied: tuple[str, ...]
) -> None:
    tools = ("get_task", "complete_task", FETCH_PAGE)
    rules = tool_rules(Settings(workspace_level=level, web=web), tools)
    assert rules.allowed == (*ORBIT_ALLOWED, "mcp__orbit__fetch_page", *allowed)
    others = tuple(tool for tool in ORBIT_DENIED if tool != "mcp__orbit__fetch_page")
    assert rules.denied == (*others, *denied)


async def test_a_launch_granted_fetch_page_denies_web_fetch_and_allows_fetch_page(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, Settings(workspace_level="shell"), tools=(*TOOLS, FETCH_PAGE))
    argv = calls(scenario)[0]["argv"]
    assert "mcp__orbit__fetch_page" in argv[argv.index("--allowedTools") + 1].split(",")
    assert argv[argv.index("--disallowedTools") + 1].split(",")[-1] == "WebFetch"


async def test_a_launch_at_no_level_granted_fetch_page_is_given_only_web_search(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, Settings(workspace_level="none"), tools=(*TOOLS, FETCH_PAGE))
    argv = calls(scenario)[0]["argv"]
    assert argv[argv.index("--tools") + 1] == "WebSearch"


async def test_an_agent_without_web_is_denied_the_web_tools(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, Settings(workspace_level="read", web=False))
    argv = calls(scenario)[0]["argv"]
    assert argv[argv.index("--disallowedTools") + 1].endswith(",WebSearch,WebFetch")
    assert "Web" not in argv[argv.index("--allowedTools") + 1]


async def test_an_agent_at_no_level_with_web_is_given_only_the_web_tools(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, Settings(workspace_level="none"))
    argv = calls(scenario)[0]["argv"]
    assert argv[argv.index("--tools") + 1] == "WebSearch,WebFetch"
    assert argv[argv.index("--allowedTools") + 1].endswith(",WebSearch,WebFetch")
    assert "--permission-mode" not in argv


async def test_agents_keep_tool_access_flags_and_orbit_tools(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, Settings(tool_access="off"))
    argv = calls(scenario)[0]["argv"]
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--allowedTools") + 1].startswith("mcp__orbit__get_task")


async def test_an_agents_effort_adds_only_its_flag(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, Settings(model="opus", tool_access="full"))
    await run_agent(runner, Settings(model="opus", tool_access="full", effort="max"))
    plain, effortful = calls(scenario)
    after_model = plain["argv"].index("opus") + 1
    flagged = [*plain["argv"][:after_model], "--effort", "max", *plain["argv"][after_model:]]
    assert (effortful["argv"], effortful["env"]) == (flagged, plain["env"])


@pytest.mark.parametrize("effort", [None, "high"])
@pytest.mark.parametrize("endpoint", [None, "http://c:4317"])
async def test_agents_run_without_the_effort_level_in_orbits_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, effort: Effort | None, endpoint: str | None
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_EFFORT_LEVEL", "low")
    stdout = lines(init("connected"), RESULT)
    runner, scenario = make_runner(tmp_path, endpoint=endpoint, stdout=stdout)

    await run_agent(runner, Settings(effort=effort))
    await run(runner, "hi", Settings(effort=effort))

    assert all("CLAUDE_CODE_EFFORT_LEVEL" not in call["env"] for call in calls(scenario))


async def test_each_agent_run_is_a_fresh_session(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner)
    await run_agent(runner)
    assert all("--resume" not in call["argv"] for call in calls(scenario))


async def test_an_agent_run_remembers_its_session_for_resuming_it(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner)
    assert runner.conversation("agent-3") == SESSION_ID


def resumed_launch(prompt: str) -> AgentLaunch:
    return AgentLaunch(
        AGENT,
        URL,
        prompt,
        Settings(),
        ".",
        "Write code.",
        TOOLS,
        WORKSPACE_ID,
        process_tag=make_id(),
        place=ContainerPlace("c1", "."),
    )


async def resume_agent(runner: ClaudeCliRunner, prompt: str) -> list[Event]:
    return [event async for event in runner.resume_agent(resumed_launch(prompt))]


async def test_a_resumed_agent_carries_its_runs_session_on_with_the_launchs_prompt(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner)

    events = await resume_agent(runner, "You were restarted.")

    first, resumed = calls(scenario)
    assert "--resume" not in first["argv"]
    assert own_args(resumed)[-2:] == ["--resume", SESSION_ID]
    assert resumed["stdin"] == "You were restarted."
    assert events[0] == TurnStarted(turn_id="agent-3", agent_id="agent-3")
    assert events[-1] == TurnFinished(turn_id="agent-3", reason="completed", agent_id="agent-3")


async def test_an_agent_without_a_session_fails_to_resume_without_starting_the_cli(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    with pytest.raises(ResumeFailed, match=r"^agent-3 has no Claude session to resume$"):
        await resume_agent(runner, "You were restarted.")
    assert not Path(f"{scenario}.calls").exists()


async def test_an_agent_whose_session_was_forgotten_fails_to_resume(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner)
    runner.set_conversation("agent-3", None)
    with pytest.raises(ResumeFailed):
        await resume_agent(runner, "You were restarted.")


async def test_a_resumed_agent_the_cli_cant_find_fails_to_resume_with_its_stderr(
    tmp_path: Path,
) -> None:
    stderr = "No conversation found with session ID: saved-7\n"
    runner, _ = make_runner(tmp_path, stderr=stderr, exit=1)
    runner.set_conversation("agent-3", "saved-7")
    with pytest.raises(ResumeFailed, match=r"^No conversation found with session ID: saved-7$"):
        await resume_agent(runner, "You were restarted.")


@pytest.mark.parametrize("status", ["failed", "needs-auth", None])
async def test_an_agent_that_cannot_reach_orbit_fails_fast(
    tmp_path: Path, status: str | None
) -> None:
    runner, _ = make_runner(tmp_path, stdout=lines(init(status), TEXT), hang=True)
    with pytest.raises(RuntimeError, match="orbit's MCP server") as raised:
        await asyncio.wait_for(run_agent(runner), 5)
    assert str(status) in str(raised.value)


async def test_an_agent_that_cannot_reach_orbit_at_first_is_started_again(tmp_path: Path) -> None:
    unreached = {"stdout": lines(init("failed")), "hang": True}
    reached = {"stdout": lines(init("connected"), TEXT, RESULT)}
    runner, scenario = make_runner(tmp_path, runs=[unreached, reached])
    events = await asyncio.wait_for(run_agent(runner), 5)
    assert len(calls(scenario)) == 2
    assert [event.type for event in events].count("turn_started") == 1
    assert events[-1] == TurnFinished(turn_id="agent-3", reason="completed", agent_id="agent-3")


async def test_an_agent_that_never_reaches_orbit_is_started_once_for_each_wait_and_once_more(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("failed")), hang=True)
    with pytest.raises(RuntimeError, match="orbit's MCP server"):
        await asyncio.wait_for(run_agent(runner), 5)
    assert len(calls(scenario)) == 3


async def test_a_pending_connection_is_not_a_failure(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, stdout=lines(init("pending"), RESULT))
    events = await run_agent(runner)
    assert events[-1] == TurnFinished(turn_id="agent-3", reason="completed", agent_id="agent-3")


async def test_an_agent_runs_in_its_working_directory(tmp_path: Path) -> None:
    work = tmp_path / "tree"
    work.mkdir()
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))
    await run_agent(runner, cwd=str(work))
    assert calls(scenario)[0]["cwd"] == str(work)


async def converse(runner: ClaudeCliRunner, prompt: str, agent: Agent = AGENT) -> list[Event]:
    launch = AgentLaunch(
        agent,
        URL,
        prompt,
        Settings(),
        ".",
        "Plan.",
        ("propose_task",),
        WORKSPACE_ID,
        process_tag=make_id(),
        place=ContainerPlace("c1", "."),
    )
    return [e async for e in runner.converse("turn-1", launch)]


async def test_a_conversation_resumes_its_own_session_turn_after_turn(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), TEXT, RESULT))
    first = await converse(runner, "Plan a CLI.")
    await converse(runner, "Smaller steps, please.")
    other = Agent(id="agent-9", role="planner", task_id="plan", token="t9")
    await converse(runner, "Hello.", other)

    assert first[0] == TurnStarted(turn_id="turn-1", agent_id="agent-3")
    assert first[-1] == TurnFinished(turn_id="turn-1", reason="completed", agent_id="agent-3")
    one, two, three = calls(scenario)
    assert "--resume" not in one["argv"]
    assert two["argv"][two["argv"].index("--resume") + 1] == SESSION_ID
    assert "--resume" not in three["argv"]
    assert two["stdin"] == "Smaller steps, please."
    allowed = "mcp__orbit__propose_task,Read,Glob,Grep,WebSearch"
    assert two["argv"][two["argv"].index("--allowedTools") + 1] == allowed
    assert two["env"]["ORBIT_AGENT_TOKEN"] == "s3cret"


RESOURCE = {
    "orbit.task.id": "t1",
    "orbit.agent.id": "agent-1",
    "orbit.role": "coder",
    "orbit.workspace.id": "w",
}
TELEMETRY_VARIABLES = (
    "CLAUDE_CODE_ENABLE_TELEMETRY",
    "OTEL_METRICS_EXPORTER",
    "OTEL_LOGS_EXPORTER",
    "OTEL_EXPORTER_OTLP_PROTOCOL",
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_RESOURCE_ATTRIBUTES",
)
HEADER_VARIABLES = (
    "OTEL_EXPORTER_OTLP_HEADERS",
    "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
    "OTEL_EXPORTER_OTLP_METRICS_HEADERS",
    "OTEL_EXPORTER_OTLP_LOGS_HEADERS",
)


TRACE_VARIABLES = (
    "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA",
    "OTEL_TRACES_EXPORTER",
    "TRACEPARENT",
    "TRACESTATE",
)
CONTENT_VARIABLES = (
    "OTEL_LOG_USER_PROMPTS",
    "OTEL_LOG_TOOL_DETAILS",
    "OTEL_LOG_TOOL_CONTENT",
    "OTEL_LOG_RAW_API_BODIES",
    "ENABLE_BETA_TRACING_DETAILED",
    "BETA_TRACING_ENDPOINT",
)
PARENT = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
LAUNCH = AgentLaunch(
    AGENT,
    URL,
    "Go.",
    Settings(),
    ".",
    "Code.",
    TOOLS,
    WORKSPACE_ID,
    process_tag=make_id(),
    place=ContainerPlace("c1", "."),
)


@pytest.fixture
def untelemetered(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (*TELEMETRY_VARIABLES, *HEADER_VARIABLES, *TRACE_VARIABLES, *CONTENT_VARIABLES):
        monkeypatch.delenv(name, raising=False)


def test_agents_send_their_metrics_and_logs_to_the_collector_describing_themselves() -> None:
    assert agent_telemetry_env("http://c:4318", "http/protobuf", RESOURCE, {}) == {
        "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
        "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA": "1",
        "OTEL_METRICS_EXPORTER": "otlp",
        "OTEL_LOGS_EXPORTER": "otlp",
        "OTEL_TRACES_EXPORTER": "otlp",
        "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
        "OTEL_EXPORTER_OTLP_ENDPOINT": "http://c:4318",
        "OTEL_RESOURCE_ATTRIBUTES": (
            "orbit.task.id=t1,orbit.agent.id=agent-1,orbit.role=coder,orbit.workspace.id=w"
        ),
    }


def test_the_resource_attributes_values_are_percent_encoded() -> None:
    env = agent_telemetry_env("http://c:4317", "grpc", {"orbit.task.id": "a b,c=d%é"}, {})

    assert env["OTEL_RESOURCE_ATTRIBUTES"] == "orbit.task.id=a%20b%2Cc%3Dd%25%C3%A9"
    assert env["OTEL_EXPORTER_OTLP_PROTOCOL"] == "grpc"


def test_without_a_collector_agents_send_no_telemetry() -> None:
    assert agent_telemetry_env(None, "http/protobuf", RESOURCE, {"TRACEPARENT": PARENT}) == {}


@pytest.mark.usefixtures("untelemetered")
def test_an_agents_traces_carry_on_the_trace_context_its_launch_carries() -> None:
    launch = replace(LAUNCH, traceparent=PARENT, tracestate="orbit=1")

    env = ClaudeCliRunner(endpoint="http://c:4317", spawner=RecordingSpawner()).env(launch)

    assert env["CLAUDE_CODE_ENHANCED_TELEMETRY_BETA"] == "1"
    assert env["OTEL_TRACES_EXPORTER"] == "otlp"
    assert (env["TRACEPARENT"], env["TRACESTATE"]) == (PARENT, "orbit=1")


@pytest.mark.usefixtures("untelemetered")
def test_an_agents_launch_without_a_trace_context_starts_no_parent() -> None:
    env = ClaudeCliRunner(endpoint="http://c:4317", spawner=RecordingSpawner()).env(LAUNCH)

    assert env["OTEL_TRACES_EXPORTER"] == "otlp"
    assert not {"TRACEPARENT", "TRACESTATE"} & set(env)


@pytest.mark.usefixtures("untelemetered")
def test_an_agent_sending_telemetry_never_inherits_orbits_own_trace_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRACEPARENT", "00-11111111111111111111111111111111-2222222222222222-01")
    monkeypatch.setenv("TRACESTATE", "foreign=1")
    runner = ClaudeCliRunner(endpoint="http://c:4317", spawner=RecordingSpawner())

    unparented = runner.env(LAUNCH)
    parented = runner.env(replace(LAUNCH, traceparent=PARENT))

    assert not {"TRACEPARENT", "TRACESTATE"} & set(unparented)
    assert parented["TRACEPARENT"] == PARENT
    assert "TRACESTATE" not in parented


@pytest.mark.usefixtures("untelemetered")
def test_without_a_collector_an_agent_gets_no_trace_variables() -> None:
    launch = replace(LAUNCH, traceparent=PARENT, tracestate="orbit=1")

    env = ClaudeCliRunner(spawner=RecordingSpawner()).env(launch)

    assert not set(TRACE_VARIABLES) & set(env)


@pytest.mark.usefixtures("untelemetered")
def test_an_agent_sending_telemetry_to_orbits_collector_gets_none_of_the_content_opt_ins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in CONTENT_VARIABLES:
        monkeypatch.setenv(name, "http://elsewhere:4318" if name.endswith("ENDPOINT") else "1")

    env = ClaudeCliRunner(endpoint="http://c:4317", spawner=RecordingSpawner()).env(LAUNCH)

    assert not set(CONTENT_VARIABLES) & set(env)
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://c:4317"


@pytest.mark.usefixtures("untelemetered")
async def test_an_agent_sends_its_telemetry_to_the_collector_without_orbits_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in HEADER_VARIABLES:
        monkeypatch.setenv(name, "Authorization=Bearer%20orbits-key")
    stdout = lines(init("connected"), RESULT)
    runner, scenario = make_runner(tmp_path, endpoint="http://c:4317", stdout=stdout)

    await run_agent(runner)

    env = calls(scenario)[0]["env"]
    assert {name: env.get(name) for name in TELEMETRY_VARIABLES} == {
        "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
        "OTEL_METRICS_EXPORTER": "otlp",
        "OTEL_LOGS_EXPORTER": "otlp",
        "OTEL_EXPORTER_OTLP_PROTOCOL": "grpc",
        "OTEL_EXPORTER_OTLP_ENDPOINT": "http://c:4317",
        "OTEL_RESOURCE_ATTRIBUTES": (
            "orbit.task.id=7,orbit.agent.id=agent-3,orbit.role=coder,orbit.workspace.id=workspace-1"
        ),
    }
    assert not set(HEADER_VARIABLES) & set(env)
    assert env["ORBIT_AGENT_TOKEN"] == "s3cret"


@pytest.mark.usefixtures("untelemetered")
async def test_the_planners_telemetry_names_no_task(tmp_path: Path) -> None:
    stdout = lines(init("connected"), RESULT)
    runner, scenario = make_runner(tmp_path, endpoint="http://c:4317", stdout=stdout)
    planner = Agent(id="agent-9", role="planner", task_id=PLAN_TASK, token="t9")

    await converse(runner, "Hello.", planner)

    attributes = calls(scenario)[0]["env"]["OTEL_RESOURCE_ATTRIBUTES"]
    assert attributes == "orbit.agent.id=agent-9,orbit.role=planner,orbit.workspace.id=workspace-1"


@pytest.mark.usefixtures("untelemetered")
async def test_without_a_collector_an_agent_sends_no_telemetry_nor_orbits_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "x-key=orbits")
    runner, scenario = make_runner(tmp_path, stdout=lines(init("connected"), RESULT))

    await run_agent(runner)

    env = calls(scenario)[0]["env"]
    assert not set(TELEMETRY_VARIABLES) & set(env)
    assert "OTEL_EXPORTER_OTLP_HEADERS" not in env


def test_the_cli_reports_orbits_tools_by_their_mcp_names() -> None:
    assert ClaudeCliRunner.orbit_tools == name_orbit_tools(orbit_tool_name)
    assert ClaudeCliRunner.orbit_tools["mcp__orbit__run_check"] == "run_check"


def test_the_cli_can_do_everything_orbit_asks_of_a_runtime_at_every_level() -> None:
    capabilities = ClaudeCliRunner(spawner=RecordingSpawner()).capabilities

    assert (capabilities.resume, capabilities.usage, capabilities.max_turns) == (True, True, True)
    assert capabilities.workspace_levels == frozenset(get_args(WorkspaceLevel))
    assert capabilities.web
    assert capabilities.effort == frozenset(get_args(Effort))
    assert capabilities.attachments == frozenset(get_args(AttachmentKind))


def test_the_cli_tells_its_usage_limits_and_api_outages_with_no_reset_time() -> None:
    runner = ClaudeCliRunner(spawner=RecordingSpawner())
    overloaded = 'API Error: 529 {"type":"error","error":{"type":"overloaded_error"}}'

    assert runner.failure("You've hit your session limit") == Failure("usage_limit")
    assert runner.failure(overloaded) == Failure("api_unavailable")


def test_the_cli_tells_no_failure_in_any_other_error() -> None:
    bad_request = 'API Error: 400 {"error":{"type":"invalid_request_error"}}'

    assert ClaudeCliRunner(spawner=RecordingSpawner()).failure(bad_request) is None


def test_a_containers_claude_settings_are_empty_so_nothing_hooks_in() -> None:
    home_files = build_claude_home_files()

    assert list(home_files) == [".claude/settings.json"]
    assert json.loads(home_files[".claude/settings.json"]) == {}


def test_a_runner_gives_a_container_its_empty_claude_settings() -> None:
    runner = ClaudeCliRunner(spawner=RecordingSpawner())

    assert runner.build_home_files(LAUNCH) == build_claude_home_files()


def test_an_agent_in_a_container_has_only_its_own_variables_none_of_orbits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ORBIT_SECRET_TEST", "leaked")
    runner = ClaudeCliRunner(spawner=RecordingSpawner())
    contained = replace(LAUNCH, place=ContainerPlace("c1", "/work/repo"))

    env = runner.env(contained)

    assert "ORBIT_SECRET_TEST" not in env
    assert (env["HOME"], env["ORBIT_AGENT_TOKEN"]) == (AGENT_HOME, "s3cret")
    assert "PATH" not in env


async def test_a_restricted_agent_in_a_container_names_its_containers_directory() -> None:
    spawner = RecordingSpawner()
    runner = ClaudeCliRunner(command=("claude-x",), spawner=spawner)
    launch = spawning_launch(Path("/host/tree"), ContainerPlace("c1", "/work/repo"))
    with pytest.raises(RuntimeError):
        [e async for e in runner.run_agent(launch)]
    [spawn] = spawner.spawns
    command = list(spawn.command)
    assert command[command.index("--add-dir") + 1] == "/work/repo"


async def test_a_restricted_agent_may_read_the_folders_handed_to_it_beside_its_directory() -> None:
    spawner = RecordingSpawner()
    runner = ClaudeCliRunner(command=("claude-x",), spawner=spawner)
    place = ContainerPlace("c1", "/work/repo", ("/work/.orbit-uploads", "/work/.orbit-contract"))
    with pytest.raises(RuntimeError):
        [e async for e in runner.run_agent(spawning_launch(Path("/host/tree"), place))]
    [spawn] = spawner.spawns
    named = [after for flag, after in pairwise(spawn.command) if flag == "--add-dir"]
    assert named == ["/work/repo", "/work/.orbit-uploads", "/work/.orbit-contract"]


def priced(cost_usd: float, input_tokens: int, own_tokens: int = 1) -> dict[str, Any]:
    return {
        **RESULT,
        "total_cost_usd": cost_usd,
        "usage": {"input_tokens": own_tokens},
        "modelUsage": {"claude-opus-5-5": {"inputTokens": input_tokens}},
    }


def finished_usages(events: list[Event]) -> list[Usage | None]:
    return [event.usage for event in events if isinstance(event, TurnFinished)]


def test_a_results_tokens_sum_every_model_its_subagents_used_not_its_own_usage() -> None:
    result = {
        **RESULT,
        "usage": {"input_tokens": 1, "output_tokens": 2},
        "modelUsage": {
            "claude-opus-5-5": {"inputTokens": 100, "outputTokens": 200, "costUSD": 0.9},
            "claude-haiku-5-5": {"inputTokens": 10, "cacheReadInputTokens": 30},
        },
        "total_cost_usd": 1.0,
        "num_turns": 4,
    }
    [finished] = translate("t", result)
    assert finished == TurnFinished(
        turn_id="t",
        reason="completed",
        usage=Usage(
            input_tokens=110, output_tokens=200, cache_read_input_tokens=30, cost_usd=1.0, turns=4
        ),
    )


def test_a_results_total_below_the_last_one_counts_nothing_below_zero() -> None:
    baseline = KnownTotal(Usage(input_tokens=500, cost_usd=2.0))
    [finished] = translate("t", priced(1.5, 400), baseline)
    assert finished == TurnFinished(turn_id="t", reason="completed", usage=Usage())


async def test_a_run_emitting_two_results_counts_the_second_since_the_first(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, stdout=lines(INIT, priced(1.0, 100), priced(1.5, 160)))
    events = await run_agent(runner)
    assert finished_usages(events) == [
        Usage(input_tokens=100, cost_usd=1.0),
        Usage(input_tokens=60, cost_usd=0.5),
    ]


async def test_a_resumed_turn_counts_its_usage_since_the_last_turns_total(
    tmp_path: Path,
) -> None:
    runs = [{"stdout": lines(INIT, priced(2.0, 200))}, {"stdout": lines(INIT, priced(3.0, 260))}]
    runner, _ = make_runner(tmp_path, runs=runs)
    first = await run(runner, "first")
    second = await run(runner, "second")
    assert finished_usages(first) == [Usage(input_tokens=200, cost_usd=2.0)]
    assert finished_usages(second) == [Usage(input_tokens=60, cost_usd=1.0)]


async def test_a_failed_resume_keeps_the_last_total_for_the_next_resumed_turn(
    tmp_path: Path,
) -> None:
    runs = [
        {"stdout": lines(INIT, priced(2.0, 200))},
        {"stdout": lines(NEVER_STARTED), "stderr": "No conversation found\n", "exit": 1},
        {"stdout": lines(INIT, priced(3.0, 260))},
    ]
    runner, _ = make_runner(tmp_path, runs=runs)
    await run(runner, "first")
    with pytest.raises(ResumeFailed):
        await run(runner, "second")
    third = await run(runner, "third")
    assert finished_usages(third) == [Usage(input_tokens=60, cost_usd=1.0)]


async def test_a_result_without_a_total_keeps_the_last_total_for_the_next_result(
    tmp_path: Path,
) -> None:
    untotalled = {"type": "result", "subtype": "success", "num_turns": 1}
    stdout = lines(INIT, priced(1.0, 100), untotalled, priced(1.5, 160))
    runner, _ = make_runner(tmp_path, stdout=stdout)
    events = await run_agent(runner)
    assert finished_usages(events)[-1] == Usage(input_tokens=60, cost_usd=0.5)


async def test_a_resumed_turn_counts_each_result_since_the_last_started_one_with_a_total(
    tmp_path: Path,
) -> None:
    untotalled = {"type": "result", "subtype": "success", "num_turns": 1}
    second = lines(INIT, NEVER_STARTED, priced(2.5, 230), untotalled, priced(3.0, 260))
    runs = [{"stdout": lines(INIT, priced(2.0, 200))}, {"stdout": second}]
    runner, _ = make_runner(tmp_path, runs=runs)
    await run(runner, "first")
    events = await run(runner, "second")
    assert finished_usages(events) == [
        Usage(input_tokens=30, cost_usd=0.5),
        Usage(turns=1),
        Usage(input_tokens=30, cost_usd=0.5),
    ]


async def test_a_resumed_turn_with_no_known_total_counts_its_own_usage_then_differences(
    tmp_path: Path,
) -> None:
    runs = [
        {"stdout": lines(INIT, priced(5.0, 500, own_tokens=7))},
        {"stdout": lines(INIT, priced(5.5, 540))},
    ]
    runner, _ = make_runner(tmp_path, runs=runs)
    runner.set_conversation("agent-3", "saved-7")
    first = await run(runner, "Carry on.")
    second = await run(runner, "And on.")
    assert finished_usages(first) == [Usage(input_tokens=7)]
    assert finished_usages(second) == [Usage(input_tokens=40, cost_usd=0.5)]


async def test_a_fresh_conversation_counts_from_zero_whatever_the_last_one_spent(
    tmp_path: Path,
) -> None:
    runs = [{"stdout": lines(INIT, priced(2.0, 200))}, {"stdout": lines(INIT, priced(0.5, 50))}]
    runner, _ = make_runner(tmp_path, runs=runs)
    await run(runner, "first")
    runner.set_conversation("agent-3", None)
    second = await run(runner, "second")
    assert finished_usages(second) == [Usage(input_tokens=50, cost_usd=0.5)]


async def test_a_conversation_set_to_another_handle_counts_its_own_usage_on_resuming(
    tmp_path: Path,
) -> None:
    runs = [{"stdout": lines(INIT, priced(2.0, 200))}, {"stdout": lines(INIT, priced(2.5, 250))}]
    runner, _ = make_runner(tmp_path, runs=runs)
    await run(runner, "first")
    runner.set_conversation("agent-3", "saved-7")
    second = await run(runner, "second")
    assert finished_usages(second) == [Usage(input_tokens=1)]


async def test_setting_the_same_conversation_keeps_its_total(tmp_path: Path) -> None:
    runs = [{"stdout": lines(INIT, priced(2.0, 200))}, {"stdout": lines(INIT, priced(2.5, 250))}]
    runner, _ = make_runner(tmp_path, runs=runs)
    await run(runner, "first")
    runner.set_conversation("agent-3", SESSION_ID)
    second = await run(runner, "second")
    assert finished_usages(second) == [Usage(input_tokens=50, cost_usd=0.5)]


async def test_a_resumed_turn_moving_to_another_session_without_a_total_forgets_the_old_total(
    tmp_path: Path,
) -> None:
    moved = {**INIT, "session_id": "moved-1"}
    runs = [
        {"stdout": lines(INIT, priced(2.0, 200))},
        {"stdout": lines(moved), "stderr": "gone\n", "exit": 1},
        {"stdout": lines(INIT, priced(2.5, 250))},
    ]
    runner, _ = make_runner(tmp_path, runs=runs)
    await run(runner, "first")
    with pytest.raises(Crashed):
        await run(runner, "second")
    assert runner.conversation("agent-3") == "moved-1"
    third = await run(runner, "third")
    assert finished_usages(third) == [Usage(input_tokens=1)]


def spoke(message_id: str, **tokens: int) -> dict[str, Any]:
    content = [{"type": "text", "text": "Working."}]
    body = {"id": message_id, "model": "claude-opus-5-5", "content": content, "usage": tokens}
    return {"type": "assistant", "message": body, "session_id": SESSION_ID}


SPOKEN = lines(
    spoke("msg_1", input_tokens=10, output_tokens=5),
    spoke("msg_1", input_tokens=10, output_tokens=5),
    spoke("msg_2", cache_creation_input_tokens=3, cache_read_input_tokens=7),
)
SPOKEN_USAGE = Usage(
    input_tokens=10, output_tokens=5, cache_creation_input_tokens=3, cache_read_input_tokens=7
)


async def collect(events: AsyncIterator[Event], seen: list[Event]) -> None:
    async for event in events:
        seen.append(event)


async def test_a_cli_killed_for_memory_before_its_result_finishes_with_what_its_messages_reported(
    tmp_path: Path,
) -> None:
    runner = contained_runner(
        tmp_path, "killed_for_memory", stdout=[*lines(INIT), *SPOKEN], exit=137
    )
    seen: list[Event] = []

    with pytest.raises(KilledForMemory):
        await collect(runner.run_agent(resumed_launch("You are agent-3.")), seen)

    assert seen[-1] == TurnFinished(
        turn_id="agent-3", agent_id="agent-3", reason="error", usage=SPOKEN_USAGE
    )


async def test_a_run_killed_for_memory_and_resumed_records_both_processes_in_full(
    tmp_path: Path,
) -> None:
    killed = {"stdout": [*lines(INIT), *SPOKEN], "exit": 137}
    resumed = {"stdout": lines(INIT, spoke("msg_3", input_tokens=50), priced(1.5, 400))}
    runner = contained_runner(tmp_path, "killed_for_memory", runs=[killed, resumed])
    seen: list[Event] = []

    with pytest.raises(KilledForMemory):
        await collect(runner.run_agent(resumed_launch("You are agent-3.")), seen)
    await collect(runner.resume_agent(resumed_launch("You were restarted.")), seen)

    assert finished_usages(seen) == [SPOKEN_USAGE, Usage(input_tokens=400, cost_usd=1.5)]


class IncompleteTurns:
    def __init__(self) -> None:
        self.noted: list[str] = []

    def note(self, turn_id: str) -> None:
        self.noted.append(turn_id)


def noting_incomplete(turns: IncompleteTurns) -> AgentLaunch:
    return replace(resumed_launch("Go."), note_incomplete_usage=turns.note)


async def test_a_cli_stopped_before_its_result_finishes_cancelled_with_what_its_messages_reported(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, stdout=[*lines(INIT), *SPOKEN], hang=True)
    turns = IncompleteTurns()
    seen: list[Event] = []
    turn = asyncio.create_task(collect(runner.run_agent(noting_incomplete(turns)), seen))
    await eventually(lambda: len([e for e in seen if isinstance(e, AssistantMessage)]) == 3)

    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(turn, 5)

    assert seen[-1] == TurnFinished(
        turn_id="agent-3", agent_id="agent-3", reason="cancelled", usage=SPOKEN_USAGE
    )
    assert turns.noted == ["agent-3"]


async def test_a_cli_stopped_with_no_usage_reported_finishes_no_turn(tmp_path: Path) -> None:
    runner, _ = make_runner(tmp_path, stdout=lines(INIT, TEXT), hang=True)
    turns = IncompleteTurns()
    seen: list[Event] = []
    turn = asyncio.create_task(collect(runner.run_agent(noting_incomplete(turns)), seen))
    await eventually(lambda: any(isinstance(e, AssistantMessage) for e in seen))

    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(turn, 5)

    assert finished_usages(seen) == []
    assert turns.noted == []


async def test_a_result_replaces_the_running_count_rather_than_adding_to_it(
    tmp_path: Path,
) -> None:
    runner, _ = make_runner(tmp_path, stdout=[*lines(INIT), *SPOKEN, *lines(priced(1.0, 100))])
    events = await run_agent(runner)
    assert finished_usages(events) == [Usage(input_tokens=100, cost_usd=1.0)]


async def test_a_cli_stopped_after_its_result_reports_nothing_more(tmp_path: Path) -> None:
    stdout = [*lines(INIT), *SPOKEN, *lines(priced(1.0, 100))]
    runner, _ = make_runner(tmp_path, stdout=stdout, hang=True)
    turns = IncompleteTurns()
    seen: list[Event] = []
    turn = asyncio.create_task(collect(runner.run_agent(noting_incomplete(turns)), seen))
    await eventually(lambda: any(isinstance(e, TurnFinished) for e in seen))

    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(turn, 5)

    assert finished_usages(seen) == [Usage(input_tokens=100, cost_usd=1.0)]
    assert turns.noted == []
