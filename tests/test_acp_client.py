"""The ACP client: requests answered by their results or errors, notifications sent and received,
responses routed by id, and the connection's end, driven by the ACP stand-in."""

import asyncio
import contextlib
import json
import os
import sys
import time
from collections.abc import AsyncIterator, Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import ContainerPlace, RunningProcess, SpawnOptions
from orbit.agent.application.tasks import make_id
from orbit.agent.external.acp_client import (
    AcpClosed,
    AcpConnection,
    AcpError,
    choose_rejection,
)
from orbit.agent.external.cli_turns import CliCommand, started
from orbit.execution.cancelling import waited_out
from tests.fake_acp import read_calls
from tests.spawner_fakes import spawn_here
from tests.waiting import eventually

FAKE_ACP = Path(__file__).parent / "fake_acp.py"
FIXTURES = Path(__file__).parent / "fixtures" / "kiro" / "acp"
# Prints a line that isn't JSON, then becomes the program its arguments name.
NOT_JSON_FIRST = (
    "import os, sys; print('not json', flush=True); "
    "os.execv(sys.executable, [sys.executable, *sys.argv[1:]])"
)
# Closes its stdin, says so in a notification, and waits with its stdout open.
STDIN_CLOSED = (
    "import os, signal; os.close(0); "
    'print(\'{"jsonrpc": "2.0", "method": "closed", "params": {}}\', flush=True); '
    "signal.pause()"
)
# Closes its stdin, asks for permission without params, then sends a notification and waits.
STDIN_CLOSED_THEN_ASKS = (
    "import os, signal; os.close(0); "
    'print(\'{"jsonrpc": "2.0", "id": 1, "method": "session/request_permission"}\', flush=True); '
    'print(\'{"jsonrpc": "2.0", "method": "after", "params": {}}\', flush=True); '
    "signal.pause()"
)

# Writes a mebibyte to stderr, then becomes the program its arguments name.
LOUD_FIRST = (
    "import os, sys; sys.stderr.write('x' * (1 << 20)); sys.stderr.flush(); "
    "os.execv(sys.executable, [sys.executable, *sys.argv[1:]])"
)
STDERR_TAIL = 64 * 1024


def recorded(name: str) -> list[dict[str, Any]]:
    """The lines of the fixture ``name``."""
    text = (FIXTURES / name).read_text()
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def sent(message: dict[str, Any]) -> dict[str, Any]:
    return {"direction": "in", "message": message}


def answered(message: dict[str, Any]) -> dict[str, Any]:
    return {"direction": "out", "message": message}


@contextlib.asynccontextmanager
async def connected(
    tmp_path: Path, prefix: tuple[str, ...] = (), **scenario: Any
) -> AsyncIterator[AcpConnection]:
    """A connection to the ACP stand-in playing ``scenario``, run after ``prefix``."""
    async with running(tmp_path, prefix, **scenario) as (_, connection):
        yield connection


class HereSpawner:
    """Starts each command here, in the directory its options name, as the runner would in the
    container its place names."""

    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> contextlib.AbstractAsyncContextManager[RunningProcess]:
        return spawn_here(command, options)


@contextlib.asynccontextmanager
async def running(
    tmp_path: Path, prefix: tuple[str, ...] = (), **scenario: Any
) -> AsyncIterator[tuple[RunningProcess, AcpConnection]]:
    """The ACP stand-in's process playing ``scenario``, run after ``prefix``, and a connection
    to it."""
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps(scenario))
    command = CliCommand(
        args=(sys.executable, *prefix, str(FAKE_ACP), str(scenario_path)),
        env=dict(os.environ),
        cwd=str(tmp_path),
        missing_hint="",
        process_tag=make_id(),
        place=ContainerPlace("c1", str(tmp_path)),
    )
    async with contextlib.AsyncExitStack() as stack:
        process = await started(stack, HereSpawner(), command, asyncio.subprocess.PIPE)
        async with AcpConnection.open(process) as connection:
            yield process, connection


async def plain_process(
    tmp_path: Path, prefix: tuple[str, ...], stderr: int | None, messages: list[dict[str, Any]]
) -> asyncio.subprocess.Process:
    """The ACP stand-in playing ``messages``, run after ``prefix``, with its stdin and stdout
    piped, its stderr ``stderr``, and the default stream limit."""
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps({"messages": messages}))
    return await asyncio.create_subprocess_exec(
        sys.executable,
        *prefix,
        str(FAKE_ACP),
        str(scenario_path),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=stderr,
    )


async def collected(connection: AcpConnection) -> list[dict[str, Any]]:
    return [message async for message in connection.read_messages()]


def lines_of(transcript: list[dict[str, Any]], direction: str) -> list[dict[str, Any]]:
    """The messages of ``transcript``'s lines going in ``direction``."""
    return [line["message"] for line in transcript if line["direction"] == direction]


async def test_the_plain_turns_requests_return_their_recorded_results_beside_its_notifications(
    tmp_path: Path,
) -> None:
    transcript = recorded("plain.jsonl")
    requests = lines_of(transcript, "in")
    results = [m["result"] for m in lines_of(transcript, "out") if "result" in m]
    notifications = [m for m in lines_of(transcript, "out") if "method" in m]
    async with connected(tmp_path, transcript="plain.jsonl", exit_at=len(transcript)) as acp:
        reading = asyncio.create_task(collected(acp))
        answers = [await acp.request(r["method"], r["params"]) for r in requests]
        messages = await reading

    assert answers == results
    assert messages == notifications


async def test_an_error_response_raises_its_code_message_and_data(tmp_path: Path) -> None:
    error = {"code": -32000, "message": "m", "data": {"retryErrorType": "SERVER_ERROR"}}
    messages = [
        sent({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        answered({"jsonrpc": "2.0", "id": 1, "error": error}),
    ]
    async with connected(tmp_path, messages=messages) as acp:
        with pytest.raises(AcpError) as raised:
            await acp.request("initialize", {})

    assert (raised.value.code, raised.value.message) == (-32000, "m")
    assert raised.value.data == {"retryErrorType": "SERVER_ERROR"}


async def test_an_error_without_data_carries_empty_data(tmp_path: Path) -> None:
    messages = [
        sent({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        answered({"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": "no"}}),
    ]
    async with connected(tmp_path, messages=messages) as acp:
        with pytest.raises(AcpError) as raised:
            await acp.request("initialize", {})

    assert raised.value.data == {}


async def test_stdout_ending_before_the_response_raises_closed_and_ends_the_messages(
    tmp_path: Path,
) -> None:
    async with connected(tmp_path, transcript="plain.jsonl", exit_at=1) as acp:
        with pytest.raises(AcpClosed):
            await acp.request("initialize", {})
        messages = await collected(acp)
        again = await collected(acp)
        with pytest.raises(AcpClosed):
            await acp.request("session/new", {})

    assert messages == again == []


async def test_writing_to_an_agent_that_has_exited_raises_closed(tmp_path: Path) -> None:
    async with running(tmp_path, exit_at=0) as (process, acp):
        await asyncio.wait_for(process.wait(), timeout=10)
        await collected(acp)
        with pytest.raises(AcpClosed):
            await acp.notify("session/cancel", {"sessionId": "s"})
        with pytest.raises(AcpClosed):
            await acp.request("session/new", {})


async def test_a_notification_the_agent_cannot_take_raises_closed(tmp_path: Path) -> None:
    async with connected(tmp_path, ("-c", STDIN_CLOSED)) as acp:
        await anext(aiter(acp.read_messages()))
        with pytest.raises(AcpClosed, match="session/cancel"):
            await acp.notify("session/cancel", {"sessionId": "s"})


async def test_a_request_the_agent_cannot_take_raises_closed(tmp_path: Path) -> None:
    async with connected(tmp_path, ("-c", STDIN_CLOSED)) as acp:
        await anext(aiter(acp.read_messages()))
        with pytest.raises(AcpClosed, match="session/new"):
            await acp.request("session/new", {})


async def test_lines_that_arent_json_objects_are_skipped(tmp_path: Path) -> None:
    notification = {"jsonrpc": "2.0", "method": "note", "params": {"n": 1}}
    messages = [
        answered("not an object"),  # type: ignore[arg-type]
        answered(notification),
    ]
    async with connected(tmp_path, ("-c", NOT_JSON_FIRST), messages=messages, exit_at=2) as acp:
        received = await collected(acp)

    assert received == [notification]


async def test_concurrent_requests_answered_in_reverse_get_their_own_results(
    tmp_path: Path,
) -> None:
    messages = [
        sent({"jsonrpc": "2.0", "id": 1, "method": "first", "params": {}}),
        sent({"jsonrpc": "2.0", "id": 2, "method": "second", "params": {}}),
        answered({"jsonrpc": "2.0", "id": 2, "result": {"is": "second"}}),
        answered({"jsonrpc": "2.0", "id": 1, "result": {"is": "first"}}),
    ]
    async with connected(tmp_path, messages=messages) as acp:
        results = await asyncio.gather(acp.request("first", {}), acp.request("second", {}))

    assert list(results) == [{"is": "first"}, {"is": "second"}]


async def test_unknown_responses_are_ignored(tmp_path: Path) -> None:
    messages = [
        sent({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        answered({"jsonrpc": "2.0", "id": 99, "result": {"is": "stray"}}),
        answered({"jsonrpc": "2.0", "id": 1, "result": "not an object"}),
    ]
    async with connected(tmp_path, messages=messages, exit_at=3) as acp:
        result = await acp.request("initialize", {})
        received = await collected(acp)

    assert result == {}
    assert received == []


async def test_an_agent_request_for_an_unknown_method_is_answered_method_not_found(
    tmp_path: Path,
) -> None:
    error = {"code": -32601, "message": "Method not found: fs/read_text_file"}
    messages = [
        answered({"jsonrpc": "2.0", "id": 7, "method": "fs/read_text_file", "params": {}}),
        sent({"jsonrpc": "2.0", "id": 7, "error": error}),
    ]
    async with connected(tmp_path, messages=messages, exit_at=2) as acp:
        received = await collected(acp)

    assert received == []
    assert read_calls(tmp_path / "scenario.json")[-1]["received"] == [
        {"jsonrpc": "2.0", "id": 7, "error": error}
    ]


def client_replies(scenario_path: Path) -> list[dict[str, Any]]:
    """The replies to the agent's requests that the stand-in's last run received."""
    received = read_calls(scenario_path)[-1]["received"]
    return [m for m in received if "id" in m and "method" not in m]


def first_with_method(messages: list[dict[str, Any]], method: str) -> dict[str, Any]:
    """The first of ``messages`` whose method is ``method``."""
    return next(m for m in messages if m.get("method") == method)


async def test_a_permission_request_is_rejected_and_the_turn_carries_on(tmp_path: Path) -> None:
    transcript = recorded("permission-rejected.jsonl")
    requests = [m for m in lines_of(transcript, "in") if "method" in m]
    permission = first_with_method(lines_of(transcript, "out"), "session/request_permission")
    async with running(
        tmp_path, transcript="permission-rejected.jsonl", exit_at=len(transcript)
    ) as (process, acp):
        reading = asyncio.create_task(collected(acp))
        answers = [await acp.request(r["method"], r["params"]) for r in requests]
        messages = await reading
        code = await asyncio.wait_for(process.wait(), timeout=10)

    assert code == 0
    assert answers[-1] == {"stopReason": "end_turn"}
    assert client_replies(tmp_path / "scenario.json") == [
        {"jsonrpc": "2.0", "id": 1, "result": choose_rejection(permission["params"])}
    ]
    assert choose_rejection(permission["params"]) == {
        "outcome": {"outcome": "selected", "optionId": "reject"}
    }
    assert permission in messages


async def test_a_reply_the_agent_cannot_take_is_dropped_and_reading_goes_on(
    tmp_path: Path,
) -> None:
    async with connected(tmp_path, ("-c", STDIN_CLOSED_THEN_ASKS)) as acp:
        messages = aiter(acp.read_messages())
        async with asyncio.timeout(10):
            first = await anext(messages)
            second = await anext(messages)

    assert first == {"jsonrpc": "2.0", "id": 1, "method": "session/request_permission"}
    assert second == {"jsonrpc": "2.0", "method": "after", "params": {}}


def option(option_id: str, kind: str) -> dict[str, str]:
    return {"optionId": option_id, "name": option_id, "kind": kind}


@pytest.mark.parametrize(
    ("options", "outcome"),
    [
        (
            [option("a", "allow_once"), option("r", "reject_once"), option("ar", "reject_always")],
            {"outcome": "selected", "optionId": "r"},
        ),
        (
            [option("a", "allow_once"), option("ar", "reject_always")],
            {"outcome": "selected", "optionId": "ar"},
        ),
        ([option("a", "allow_once"), option("aa", "allow_always")], {"outcome": "cancelled"}),
        ([], {"outcome": "cancelled"}),
        ([{"optionId": "x", "kind": []}], {"outcome": "cancelled"}),
        ([{"optionId": "x", "kind": {}}], {"outcome": "cancelled"}),
        (
            [{"optionId": {"a": 1}, "kind": "reject_once"}, option("ar", "reject_always")],
            {"outcome": "selected", "optionId": "ar"},
        ),
        ([{"optionId": 7, "kind": "reject_once"}], {"outcome": "cancelled"}),
        (
            [option("r", "reject_once"), {"optionId": "x", "kind": []}],
            {"outcome": "selected", "optionId": "r"},
        ),
    ],
)
def test_a_rejection_selects_reject_once_then_reject_always_else_cancels(
    options: list[dict[str, object]], outcome: dict[str, str]
) -> None:
    assert choose_rejection({"options": options}) == {"outcome": outcome}


def test_a_rejection_without_an_options_list_cancels() -> None:
    assert choose_rejection({"options": "none"}) == {"outcome": {"outcome": "cancelled"}}


def received_methods(scenario_path: Path) -> list[object]:
    """The methods of the messages the stand-in's runs of ``scenario_path`` have received."""
    return [m.get("method") for call in read_calls(scenario_path) for m in call["received"]]


async def test_a_cancelled_requests_late_response_is_dropped_and_reading_goes_on(
    tmp_path: Path,
) -> None:
    messages = [
        sent({"jsonrpc": "2.0", "id": 1, "method": "slow", "params": {}}),
        sent({"jsonrpc": "2.0", "id": 2, "method": "next", "params": {}}),
        answered({"jsonrpc": "2.0", "id": 1, "result": {"is": "late"}}),
        answered({"jsonrpc": "2.0", "id": 2, "result": {"is": "next"}}),
    ]
    async with connected(tmp_path, messages=messages) as acp:
        slow = asyncio.create_task(acp.request("slow", {}))
        await eventually(lambda: "slow" in received_methods(tmp_path / "scenario.json"))
        slow.cancel()
        with pytest.raises(asyncio.CancelledError):
            await slow
        async with asyncio.timeout(10):
            result = await acp.request("next", {})

    assert result == {"is": "next"}


async def test_a_notification_is_sent_as_a_json_rpc_line(tmp_path: Path) -> None:
    cancel = {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": "s"}}
    async with connected(tmp_path, messages=[sent(cancel)], exit_at=1) as acp:
        await acp.notify("session/cancel", {"sessionId": "s"})
        await collected(acp)

    assert read_calls(tmp_path / "scenario.json")[-1]["received"] == [cancel]


async def test_leaving_the_connection_leaves_no_task_pending(tmp_path: Path) -> None:
    async with connected(tmp_path, transcript="plain.jsonl") as acp:
        await acp.request("initialize", {})

    assert asyncio.all_tasks() == {asyncio.current_task()}


async def test_a_mebibyte_on_stderr_doesnt_stop_the_agent_answering(tmp_path: Path) -> None:
    messages = [
        sent({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        answered({"jsonrpc": "2.0", "id": 1, "result": {"is": "up"}}),
    ]
    # The default stream limit stops reading a pipe at 128 KiB, as the OS buffer would.
    process = await plain_process(tmp_path, ("-c", LOUD_FIRST), asyncio.subprocess.PIPE, messages)
    async with AcpConnection.open(process) as acp:
        async with asyncio.timeout(10):
            result = await acp.request("initialize", {})
    process.kill()
    await process.wait()

    assert result == {"is": "up"}


async def test_the_stderr_tail_holds_the_end_of_what_the_agent_wrote_within_the_bound(
    tmp_path: Path,
) -> None:
    written = "".join(f"line {n}\n" for n in range(20000)) + "the end\n"
    async with running(tmp_path, exit_at=0, stderr=written) as (process, acp):
        await asyncio.wait_for(process.wait(), timeout=10)
        await eventually(lambda: acp.read_stderr().endswith("the end"))
        tail = acp.read_stderr()

    assert len(tail.encode()) <= STDERR_TAIL
    assert written.strip().endswith(tail)
    assert len(tail) > STDERR_TAIL // 2


async def test_an_agent_without_piped_stderr_has_an_empty_tail(tmp_path: Path) -> None:
    process = await plain_process(tmp_path, (), None, [])
    async with AcpConnection.open(process) as acp:
        process.kill()
        await collected(acp)
        tail = acp.read_stderr()
    await asyncio.wait_for(process.wait(), timeout=10)

    assert tail == ""
    assert asyncio.all_tasks() == {asyncio.current_task()}


async def test_leaving_the_connection_while_stderr_is_open_leaves_no_task_pending(
    tmp_path: Path,
) -> None:
    async with connected(tmp_path, ("-c", STDIN_CLOSED)) as acp:
        await anext(aiter(acp.read_messages()))

    assert asyncio.all_tasks() == {asyncio.current_task()}


async def prompted(tmp_path: Path, acp: AcpConnection) -> tuple[str, asyncio.Task[dict[str, Any]]]:
    """The session ``cancel.jsonl`` opens, and its prompt, received by the stand-in and in
    flight."""
    initialize, new, prompt = lines_of(recorded("cancel.jsonl"), "in")[:3]
    await acp.request(initialize["method"], initialize["params"])
    session = await acp.request(new["method"], new["params"])
    in_flight = asyncio.create_task(acp.request(prompt["method"], prompt["params"]))
    await eventually(lambda: "session/prompt" in received_methods(tmp_path / "scenario.json"))
    return session["sessionId"], in_flight


async def test_cancelling_a_turn_sends_the_cancel_and_returns_the_prompts_result(
    tmp_path: Path,
) -> None:
    async with connected(tmp_path, transcript="cancel.jsonl") as acp:
        session_id, in_flight = await prompted(tmp_path, acp)
        result = await acp.cancel(session_id, in_flight, timedelta(seconds=10))

    received = read_calls(tmp_path / "scenario.json")[-1]["received"]
    cancel = {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session_id}}
    assert result == {"stopReason": "cancelled"}
    assert cancel in received


async def test_a_cancel_the_agent_ignores_returns_none_after_the_grace(tmp_path: Path) -> None:
    async with connected(tmp_path, transcript="cancel.jsonl", ignore_cancel=True) as acp:
        session_id, in_flight = await prompted(tmp_path, acp)
        started_at = time.monotonic()
        result = await acp.cancel(session_id, in_flight, timedelta(seconds=0.2))
        elapsed = time.monotonic() - started_at
        in_flight.cancel()

    assert result is None
    assert 0.2 <= elapsed < 5


async def test_an_agent_exiting_during_the_grace_returns_none(tmp_path: Path) -> None:
    cancel_line = next(
        index
        for index, line in enumerate(recorded("cancel.jsonl"))
        if line["message"].get("method") == "session/cancel"
    )
    async with connected(tmp_path, transcript="cancel.jsonl", exit_at=cancel_line + 1) as acp:
        session_id, in_flight = await prompted(tmp_path, acp)
        async with asyncio.timeout(5):
            result = await acp.cancel(session_id, in_flight, timedelta(seconds=10))

    assert result is None


async def test_a_turn_is_cancelled_while_its_callers_task_is_being_cancelled(
    tmp_path: Path,
) -> None:
    results: list[dict[str, Any] | None] = []
    async with connected(tmp_path, transcript="cancel.jsonl") as acp:
        session_id, in_flight = await prompted(tmp_path, acp)

        async def waiting_then_cancelling() -> None:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                grace = timedelta(seconds=10)
                results.append(await waited_out(acp.cancel(session_id, in_flight, grace)))
                raise

        caller = asyncio.create_task(waiting_then_cancelling())
        await asyncio.sleep(0)
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller

    assert results == [{"stopReason": "cancelled"}]


async def test_a_cancel_after_the_callers_task_cancelled_the_prompt_returns_none(
    tmp_path: Path,
) -> None:
    results: list[dict[str, Any] | None] = []
    async with connected(tmp_path, transcript="cancel.jsonl") as acp:
        session_id, in_flight = await prompted(tmp_path, acp)

        async def awaiting_then_cancelling() -> None:
            try:
                await in_flight
            except asyncio.CancelledError:
                grace = timedelta(seconds=10)
                results.append(await waited_out(acp.cancel(session_id, in_flight, grace)))
                raise

        caller = asyncio.create_task(awaiting_then_cancelling())
        await asyncio.sleep(0)
        caller.cancel()
        async with asyncio.timeout(5):
            with pytest.raises(asyncio.CancelledError):
                await caller

    assert in_flight.cancelled()
    assert results == [None]


async def test_a_prompt_ending_in_an_error_after_the_cancel_returns_none(tmp_path: Path) -> None:
    prompt = {"jsonrpc": "2.0", "id": 1, "method": "session/prompt", "params": {}}
    cancel = {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": "s"}}
    error = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "aborted"}}
    messages = [sent(prompt), sent(cancel), answered(error)]
    async with connected(tmp_path, messages=messages) as acp:
        in_flight = asyncio.create_task(acp.request("session/prompt", {}))
        await eventually(lambda: "session/prompt" in received_methods(tmp_path / "scenario.json"))
        async with asyncio.timeout(5):
            result = await acp.cancel("s", in_flight, timedelta(seconds=10))

    assert result is None
    assert isinstance(in_flight.exception(), AcpError)


async def test_a_cancel_after_the_agent_has_exited_returns_none(tmp_path: Path) -> None:
    prompt_line = next(
        index
        for index, line in enumerate(recorded("cancel.jsonl"))
        if line["message"].get("method") == "session/prompt"
    )
    async with connected(tmp_path, transcript="cancel.jsonl", exit_at=prompt_line + 1) as acp:
        session_id, in_flight = await prompted(tmp_path, acp)
        async with asyncio.timeout(5):
            await asyncio.wait({in_flight})
            result = await acp.cancel(session_id, in_flight, timedelta(seconds=10))

    assert isinstance(in_flight.exception(), AcpClosed)
    assert result is None
