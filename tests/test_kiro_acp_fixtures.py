"""The Kiro ACP fixtures, captured from kiro-cli by scripts/capture_kiro_acp_fixtures.py: what
they hold for the tests that use them, and nothing of the machine, account or tokens they were
captured with."""

import importlib.util
import json
import re
import secrets
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ACP = Path(__file__).parent / "fixtures" / "kiro" / "acp"
CAPTURE_SCRIPT = Path(__file__).parent.parent / "scripts" / "capture_kiro_acp_fixtures.py"
FIXTURES = sorted(ACP.glob("*.jsonl"))

# A home other than the placeholder's; a token: after ``Bearer`` anything but the placeholder, or
# anything as long as the capture's tokens but Kiro's ids built on a uuid; a session id other
# than a numbered one; or an email address other than the placeholder.
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
LEAKS = re.compile(
    rf"/home/(?!user\b)|Bearer (?!TOKEN\b)|(?<![\w-])(?![\w-]*{UUID})[\w-]{{43,}}"
    r"|sess_(?!00000000-0000-0000-0000-\d{12}\b)"
    r"|(?<![\w.+-])(?!user@example\.com\b)[\w.+-]+@[\w-]+\.[\w.-]*[a-zA-Z]"
)


def capture_script() -> ModuleType:
    """The capture script, loaded as a module."""
    spec = importlib.util.spec_from_file_location("capture_kiro_acp_fixtures", CAPTURE_SCRIPT)
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


def lines(fixture: Path) -> list[dict[str, Any]]:
    """The transcript lines in ``fixture``, one per line."""
    return [json.loads(line) for line in fixture.read_text().splitlines()]


def updates(fixture: Path) -> list[dict[str, Any]]:
    """The ``session/update`` updates Kiro sent in ``fixture``, in order."""
    return [
        line["message"]["params"]["update"]
        for line in lines(fixture)
        if line["message"].get("method") == "session/update"
    ]


def is_replayed(message: dict[str, Any]) -> bool:
    """Whether ``message`` is an update Kiro marks as replayed history."""
    update = message.get("params", {}).get("update", {})
    return bool(update.get("_meta", {}).get("kiro", {}).get("replay"))


def is_orbit_status(message: dict[str, Any], status: str) -> bool:
    """Whether ``message`` is Kiro's status saying orbit's MCP server is ``status``."""
    servers = message.get("params", {}).get("servers", [])
    return message.get("method") == "_kiro/mcp/status" and any(
        server["name"] == "orbit" and server["status"] == status for server in servers
    )


def is_orbit_connected(message: dict[str, Any]) -> bool:
    """Whether ``message`` is Kiro's status saying orbit's MCP server is connected."""
    return is_orbit_status(message, "connected")


def sent(fixture: Path, direction: str) -> list[dict[str, Any]]:
    """The messages in ``fixture`` going ``direction``, in order."""
    return [line["message"] for line in lines(fixture) if line["direction"] == direction]


def is_response(message: dict[str, Any], request_id: int) -> bool:
    """Whether ``message`` is the response to request ``request_id``."""
    return message.get("id") == request_id and "method" not in message


def first_index(messages: list[dict[str, Any]], method: str) -> int:
    """The index in ``messages`` of the first request for ``method``."""
    return next(i for i, message in enumerate(messages) if message.get("method") == method)


def response_index(messages: list[dict[str, Any]], method: str) -> int:
    """The index in ``messages`` of the response to the first request for ``method``."""
    request_id = messages[first_index(messages, method)]["id"]
    return next(i for i, message in enumerate(messages) if is_response(message, request_id))


def update_index(messages: list[dict[str, Any]], kind: str) -> int:
    """The index in ``messages`` of the first ``session/update`` whose update is ``kind``."""
    return next(
        i
        for i, message in enumerate(messages)
        if message.get("method") == "session/update"
        and message["params"]["update"]["sessionUpdate"] == kind
    )


def prompt_response(fixture: Path) -> dict[str, Any]:
    """The response Kiro sent to the first ``session/prompt`` in ``fixture``."""
    messages = [line["message"] for line in lines(fixture)]
    response: dict[str, Any] = messages[response_index(messages, "session/prompt")]
    return response


def connected_after(messages: list[dict[str, Any]], start: int) -> int:
    """The index in ``messages`` of the first status after ``start`` saying orbit's MCP server
    is connected."""
    return next(i for i in range(start + 1, len(messages)) if is_orbit_connected(messages[i]))


def test_every_run_is_captured() -> None:
    names = {fixture.name for fixture in FIXTURES}
    assert names == {
        "plain.jsonl",
        "orbit-tools.jsonl",
        "resume-first.jsonl",
        "resume-second.jsonl",
        "permission-rejected.jsonl",
        "shell.jsonl",
        "cancel.jsonl",
        "outage.jsonl",
        "bad-model.jsonl",
        "mcp-unreachable.jsonl",
        "unknown-session.jsonl",
    }


def test_the_capture_script_runs_exactly_the_captured_fixtures() -> None:
    names = {f"{name}.jsonl" for name in capture_script().fixture_names()}
    assert names == {fixture.name for fixture in FIXTURES}


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda fixture: fixture.name)
def test_a_fixture_is_json_lines_of_directed_json_rpc_messages(fixture: Path) -> None:
    transcript = lines(fixture)
    assert transcript
    assert all(set(line) == {"direction", "message"} for line in transcript)
    assert all(line["direction"] in {"in", "out"} for line in transcript)
    assert all(line["message"]["jsonrpc"] == "2.0" for line in transcript)


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda fixture: fixture.name)
def test_a_fixture_holds_no_home_path_token_session_or_email(fixture: Path) -> None:
    assert LEAKS.search(fixture.read_text()) is None


@pytest.mark.parametrize(
    "leak",
    [
        '{"path":"/home/korisd/orbit"}',
        '{"Authorization":"Bearer abc123"}',
        f'{{"text":"{secrets.token_urlsafe(32)}"}}',
        '{"sessionId":"sess_602343f0-620e-4302-b774-3a0cd7867f93"}',
        '{"email":"someone@gmail.com"}',
    ],
    ids=["home", "bearer", "token", "session", "email"],
)
def test_the_leak_check_catches_a_leak(leak: str) -> None:
    assert LEAKS.search(leak)


def test_the_leak_check_passes_the_placeholders() -> None:
    placeholders = (
        '{"path":"/home/user/orbit","Authorization":"Bearer TOKEN",'
        '"sessionId":"sess_00000000-0000-0000-0000-000000000001","email":"user@example.com",'
        '"tag":"@orbit/get_task"}'
    )
    assert LEAKS.search(placeholders) is None


def test_the_agent_calls_orbits_tools_through_its_mcp_server() -> None:
    calls = [
        update["title"]
        for update in updates(ACP / "orbit-tools.jsonl")
        if update["sessionUpdate"] == "tool_call"
        and update["_meta"]["kiro"].get("serverName") == "orbit"
    ]
    assert calls == ["@orbit/get_task", "@orbit/report_progress", "@orbit/complete_task"]


def test_the_prompt_ends_in_a_response_with_a_stop_reason() -> None:
    messages = [line["message"] for line in lines(ACP / "orbit-tools.jsonl")]
    response = messages[response_index(messages, "session/prompt")]
    assert isinstance(response["result"]["stopReason"], str)


def test_a_resume_replays_history_then_moves_to_the_new_config_before_prompting() -> None:
    messages = [line["message"] for line in lines(ACP / "resume-second.jsonl")]
    replayed = [i for i, message in enumerate(messages) if is_replayed(message)]
    set_mode = first_index(messages, "session/set_mode")
    connected = connected_after(messages, set_mode)
    assert replayed
    assert max(replayed) < response_index(messages, "session/load") < set_mode < connected
    assert connected < first_index(messages, "session/prompt")


def test_a_resumed_session_remembers_the_number() -> None:
    answer = "".join(
        update["content"]["text"]
        for update in updates(ACP / "resume-second.jsonl")
        if update["sessionUpdate"] == "agent_message_chunk"
        and not update.get("_meta", {}).get("kiro", {}).get("replay")
    )
    assert "7421" in answer


def test_a_rejected_permission_fails_the_tool_call() -> None:
    fixture = ACP / "permission-rejected.jsonl"
    kiro = sent(fixture, "out")
    request = kiro[first_index(kiro, "session/request_permission")]
    kinds = {option["kind"]: option["optionId"] for option in request["params"]["options"]}
    reply = next(message for message in sent(fixture, "in") if is_response(message, request["id"]))
    statuses = [
        update.get("status")
        for update in updates(fixture)
        if update["sessionUpdate"] == "tool_call_update"
    ]
    response = prompt_response(fixture)
    assert reply["result"] == {"outcome": {"outcome": "selected", "optionId": kinds["reject_once"]}}
    assert "failed" in statuses
    assert response["result"]["stopReason"] == "end_turn"


def test_a_shell_call_is_titled_run_command_with_its_command_as_a_string() -> None:
    fixture = ACP / "shell.jsonl"
    [call] = [update for update in updates(fixture) if update["sessionUpdate"] == "tool_call"]
    statuses = [
        update.get("status")
        for update in updates(fixture)
        if update["sessionUpdate"] == "tool_call_update"
    ]
    assert call["title"] == "Run Command"
    assert "toolName" not in call["_meta"]["kiro"]
    assert call["rawInput"]["command"] == "echo hi"
    assert statuses[-1] == "completed"
    assert prompt_response(fixture)["result"]["stopReason"] == "end_turn"


def test_a_cancelled_prompt_ends_in_a_cancelled_stop_reason() -> None:
    transcript = lines(ACP / "cancel.jsonl")
    messages = [line["message"] for line in transcript]
    cancels = [
        line
        for line in transcript
        if line["direction"] == "in" and line["message"].get("method") == "session/cancel"
    ]
    responded = response_index(messages, "session/prompt")
    cancelled = first_index(messages, "session/cancel")
    assert cancels
    assert update_index(messages, "agent_message_chunk") < cancelled < responded
    assert messages[responded]["result"]["stopReason"] == "cancelled"


def prompt_error(fixture: Path) -> dict[str, Any]:
    """The JSON-RPC error Kiro answered the prompt in ``fixture`` with."""
    error: dict[str, Any] = prompt_response(fixture)["error"]
    return error


def display_errors(fixture: Path) -> list[str]:
    """The error types of the errors Kiro's ``session_info_update`` updates in ``fixture`` ask
    the client to display, in order."""
    return [
        update["_meta"]["kiro"]["displayError"]["errorType"]
        for update in updates(fixture)
        if update["sessionUpdate"] == "session_info_update"
        and "displayError" in update.get("_meta", {}).get("kiro", {})
    ]


def test_an_outage_answers_the_prompt_with_a_server_error() -> None:
    assert prompt_error(ACP / "outage.jsonl")["data"] == {
        "errorType": "ModelRegistryUnavailableError",
        "retryErrorType": "SERVER_ERROR",
    }


def test_an_unknown_model_answers_the_prompt_with_an_error_naming_it() -> None:
    error = prompt_error(ACP / "bad-model.jsonl")
    assert "no-such-model" in json.dumps(error)
    assert error["data"]["errorType"] == "AgentModelPinUnservableError"
    assert error["data"]["retryErrorType"] == "CLIENT_ERROR"


def test_an_unreachable_orbit_server_fails_without_a_prompt() -> None:
    messages = [line["message"] for line in lines(ACP / "mcp-unreachable.jsonl")]
    assert any(is_orbit_status(message, "failed") for message in messages)
    assert "mcp_connection_error" in display_errors(ACP / "mcp-unreachable.jsonl")
    assert all(message.get("method") != "session/prompt" for message in messages)


def test_loading_an_unknown_session_replays_nothing() -> None:
    messages = [line["message"] for line in lines(ACP / "unknown-session.jsonl")]
    loaded = response_index(messages, "session/load")
    assert "result" in messages[loaded]
    assert not any(is_replayed(message) for message in messages[:loaded])


def anonymised(output: str) -> str:
    """``output`` as the capture script anonymises it, with tokens ``secret-a`` and
    ``secret-b``, home ``/home/kiro`` and email ``kiro@mail.test``."""
    script = capture_script()
    result: str = script.anonymised(
        output, ["secret-a", "secret-b"], "/home/kiro", "kiro@mail.test"
    )
    return result


def test_anonymising_keeps_lines_that_are_not_json() -> None:
    output = '{"jsonrpc": "2.0"}\nWarning: slow\n\n{"jsonrpc": "2.0"}\n'
    assert anonymised(output) == output


def test_anonymising_replaces_the_home_tokens_and_email_on_every_line() -> None:
    output = (
        '{"path": "/home/kiro/x", "auth": "Bearer secret-a", "email": "kiro@mail.test"}\n'
        "Warning: /home/kiro secret-b kiro@mail.test\n"
    )
    assert anonymised(output) == (
        '{"path": "/home/user/x", "auth": "Bearer TOKEN", "email": "user@example.com"}\n'
        "Warning: /home/user TOKEN user@example.com\n"
    )


def test_anonymising_numbers_session_ids_in_order_of_first_appearance() -> None:
    one = "sess_602343f0-620e-4302-b774-3a0cd7867f93"
    two = "sess_9d0b6a47-5d5c-4a67-8c3a-2a8f2f3b9e10"
    output = (
        f'{{"sessionId": "{one}"}}\n'
        f'{{"params": {{"sessionId": "{two}"}}}}\n'
        f'{{"_meta": {{"id": "{one}"}}}}\n'
    )
    assert anonymised(output) == (
        '{"sessionId": "sess_00000000-0000-0000-0000-000000000001"}\n'
        '{"params": {"sessionId": "sess_00000000-0000-0000-0000-000000000002"}}\n'
        '{"_meta": {"id": "sess_00000000-0000-0000-0000-000000000001"}}\n'
    )


def test_anonymising_replaces_request_ids() -> None:
    output = (
        '{"requestId": "12345678-abcd-4def-8abc-1234567890ab"}\n'
        '{"requestIds": ["23456789-abcd-4def-8abc-1234567890ab", "x-1"]}\n'
    )
    assert anonymised(output) == (
        '{"requestId": "REQUEST"}\n{"requestIds": ["REQUEST", "REQUEST"]}\n'
    )


def test_anonymising_replaces_request_ids_in_free_text() -> None:
    output = (
        '{"error": {"message": "failed (request id: 12345678-abcd-4def-8abc-1234567890ab)"}}\n'
        "Request-Id: 23456789-abcd-4def-8abc-1234567890ab\n"
    )
    assert anonymised(output) == (
        '{"error": {"message": "failed (request id: REQUEST)"}}\nRequest-Id: REQUEST\n'
    )


def model_update(current: str) -> dict[str, Any]:
    """A transcript line of Kiro's ``config_option_update`` whose model option is at
    ``current`` and lists ``auto`` and the resume's second model."""
    model = {
        "type": "select",
        "id": "model",
        "category": "model",
        "currentValue": current,
        "options": [{"value": "auto"}, {"value": "claude-sonnet-4.5"}],
    }
    mode = {"type": "select", "id": "mode", "category": "mode", "currentValue": "claude-sonnet-4.5"}
    update = {"sessionUpdate": "config_option_update", "configOptions": [mode, model]}
    message = {"method": "session/update", "params": {"update": update}}
    return {"direction": "out", "message": message}


def test_a_model_listed_but_not_current_is_not_the_model_a_session_is_on() -> None:
    assert not capture_script().is_on_model([model_update("auto")], "claude-sonnet-4.5")


def test_the_current_model_is_the_model_a_session_is_on() -> None:
    assert capture_script().is_on_model([model_update("claude-sonnet-4.5")], "claude-sonnet-4.5")


def test_a_plain_run_is_not_on_the_resumes_second_model() -> None:
    assert not capture_script().is_on_model(lines(ACP / "plain.jsonl"), "claude-sonnet-4.5")


def test_a_resumed_session_moves_to_the_second_model() -> None:
    assert capture_script().is_on_model(lines(ACP / "resume-second.jsonl"), "claude-sonnet-4.5")
