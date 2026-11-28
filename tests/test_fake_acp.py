"""The ACP stand-in, ``tests/fake_acp.py``, run as a script: replaying a captured transcript to a
client, refusing one that strays from it, and recording what the client sent."""

import json
import os
import queue
import signal
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Any

import pytest

from tests.fake_acp import RECORDED_ENV, read_calls
from tests.waiting import eventually_sync

FAKE_ACP = Path(__file__).parent / "fake_acp.py"
ACP = Path(__file__).parent / "fixtures" / "kiro" / "acp"
TIMEOUT = 10
CLIENT_ID_OFFSET = 100


class Client:
    """A client of the fake running ``scenario``, reading what it writes on a thread of its own.

    ``tmp_path`` is where the scenario file goes, and ``cwd`` and ``env`` what the fake runs
    in, the test's own when absent."""

    def __init__(
        self,
        tmp_path: Path,
        scenario: dict[str, Any],
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self.scenario_path = tmp_path / "scenario.json"
        self.scenario_path.write_text(json.dumps(scenario))
        self.process = subprocess.Popen(
            [sys.executable, str(FAKE_ACP), str(self.scenario_path), "acp", "--trust"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=cwd,
            env=env,
        )
        self.lines: queue.Queue[str] = queue.Queue()
        assert self.process.stdout is not None
        self.pump = threading.Thread(target=self._pump, args=(self.process.stdout,), daemon=True)
        self.pump.start()

    def _pump(self, stdout: IO[str]) -> None:
        for line in stdout:
            self.lines.put(line)

    def send(self, message: dict[str, Any]) -> None:
        """Write ``message`` to the fake's stdin."""
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def close(self) -> None:
        """Close the fake's stdin."""
        assert self.process.stdin is not None
        self.process.stdin.close()

    def receive(self) -> dict[str, Any]:
        """The next message the fake writes, waiting a while at most."""
        message: dict[str, Any] = json.loads(self.lines.get(timeout=TIMEOUT))
        return message

    def receive_until(self, method: str) -> list[dict[str, Any]]:
        """The messages the fake writes up to and including the first with ``method``."""
        received = [self.receive()]
        return (
            received
            if received[-1].get("method") == method
            else [*received, *self.receive_until(method)]
        )

    def wait(self) -> tuple[int, str]:
        """The fake's exit code and stderr, once it exits."""
        assert self.process.stderr is not None
        code = self.process.wait(timeout=TIMEOUT)
        return code, self.process.stderr.read()

    def remaining(self) -> list[dict[str, Any]]:
        """The messages the fake wrote that haven't been received, once it has exited."""
        self.process.wait(timeout=TIMEOUT)
        self.pump.join(timeout=TIMEOUT)
        return [json.loads(line) for line in iter_queue(self.lines)]

    def calls(self) -> list[dict[str, Any]]:
        """The calls the fakes on this scenario recorded, in start order, none before one
        starts."""
        return read_calls(self.scenario_path)

    def received(self) -> list[dict[str, Any]]:
        """The messages the fake has recorded receiving so far."""
        calls = self.calls()
        return calls[0]["received"] if calls else []


def iter_queue(lines: queue.Queue[str]) -> Iterator[str]:
    """The lines waiting in ``lines``."""
    while not lines.empty():
        yield lines.get_nowait()


@pytest.fixture
def clients() -> Iterator[list[Client]]:
    """The clients a test starts, whose fakes are killed when it ends."""
    started: list[Client] = []
    yield started
    for client in started:
        if client.process.poll() is None:
            client.process.kill()
        client.process.wait(timeout=TIMEOUT)


def transcript(name: str) -> list[dict[str, Any]]:
    """The lines of the ACP fixture ``name``."""
    return [json.loads(line) for line in (ACP / name).read_text().splitlines()]


def with_client_id(message: dict[str, Any]) -> dict[str, Any]:
    """``message`` as a client of its own ids would send it: a request's id moved up."""
    is_request = "method" in message and "id" in message
    return {**message, "id": message["id"] + CLIENT_ID_OFFSET} if is_request else message


def recorded_out(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The agent's messages in ``lines``, responses carrying the client's ids."""
    return [client_view(line["message"]) for line in lines if line["direction"] == "out"]


def client_view(message: dict[str, Any]) -> dict[str, Any]:
    """The agent's ``message`` as the client should see it: a response with the client's id."""
    is_response = "method" not in message
    return {**message, "id": message["id"] + CLIENT_ID_OFFSET} if is_response else message


def start(clients: list[Client], tmp_path: Path, **scenario: Any) -> Client:
    """A client of a fake playing ``scenario``, killed when the test ends."""
    client = Client(tmp_path, scenario)
    clients.append(client)
    return client


def test_a_client_sending_the_recorded_messages_receives_every_reply_with_its_own_ids(
    clients: list[Client], tmp_path: Path
) -> None:
    lines = transcript("plain.jsonl")
    client = start(clients, tmp_path, transcript="plain.jsonl")
    for line in lines:
        if line["direction"] == "in":
            client.send(with_client_id(line["message"]))
    client.close()

    code, _ = client.wait()

    assert code == 0
    assert client.remaining() == recorded_out(lines)


def test_a_message_other_than_the_expected_one_exits_99_with_both_on_stderr(
    clients: list[Client], tmp_path: Path
) -> None:
    lines = transcript("plain.jsonl")
    prompt = next(
        line["message"] for line in lines if line["message"].get("method") == "session/prompt"
    )
    client = start(clients, tmp_path, transcript="plain.jsonl")
    client.send(lines[0]["message"])
    client.send(prompt)

    code, stderr = client.wait()

    assert code == 99
    assert '"method": "session/new"' in stderr
    assert '"method": "session/prompt"' in stderr


def first_turn(name: str) -> list[dict[str, Any]]:
    """The client's messages in fixture ``name`` up to and including its first prompt."""
    sent = [line["message"] for line in transcript(name) if line["direction"] == "in"]
    methods = [message.get("method") for message in sent]
    return sent[: methods.index("session/prompt") + 1]


def test_the_agent_s_permission_request_waits_for_the_client_s_reply(
    clients: list[Client], tmp_path: Path
) -> None:
    client = start(clients, tmp_path, transcript="permission-rejected.jsonl")
    for message in first_turn("permission-rejected.jsonl"):
        client.send(message)
    client.receive_until("session/request_permission")
    client.close()

    client.wait()

    assert client.remaining() == []


def test_the_client_s_reply_to_a_permission_request_is_recorded(
    clients: list[Client], tmp_path: Path
) -> None:
    reply = {"jsonrpc": "2.0", "id": 1, "result": {"outcome": {"outcome": "cancelled"}}}
    client = start(clients, tmp_path, transcript="permission-rejected.jsonl")
    for message in first_turn("permission-rejected.jsonl"):
        client.send(message)
    request = client.receive_until("session/request_permission")[-1]
    client.send({**reply, "id": request["id"]})
    client.close()

    code, _ = client.wait()

    assert code == 0
    assert client.calls()[0]["received"][-1] == reply
    assert client.remaining()[-1]["id"] == 3


def outs_before_cancel(name: str) -> int:
    """How many messages the agent sends in fixture ``name`` before the client's cancel."""
    lines = transcript(name)
    methods = [line["message"].get("method") for line in lines]
    return sum(line["direction"] == "out" for line in lines[: methods.index("session/cancel")])


def test_an_ignored_cancel_writes_nothing_and_the_fake_runs_until_signalled(
    clients: list[Client], tmp_path: Path
) -> None:
    cancel = {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": "s"}}
    client = start(clients, tmp_path, transcript="cancel.jsonl", ignore_cancel=True)
    for message in first_turn("cancel.jsonl"):
        client.send(message)
    for _ in range(outs_before_cancel("cancel.jsonl")):
        client.receive()
    client.send(cancel)
    eventually_sync(lambda: client.received()[-1:] == [cancel])

    assert client.process.poll() is None
    client.process.send_signal(signal.SIGTERM)
    assert client.wait()[0] == 0
    assert client.remaining() == []


def test_exit_at_exits_there_with_the_scenario_s_code_and_stderr(
    clients: list[Client], tmp_path: Path
) -> None:
    lines = transcript("plain.jsonl")
    client = start(clients, tmp_path, transcript="plain.jsonl", exit_at=2, exit=3, stderr="boom")
    client.send(lines[0]["message"])

    assert client.wait() == (3, "boom")
    assert client.remaining() == [lines[1]["message"]]


def test_the_config_session_new_names_is_recorded_from_the_agents_dir(
    clients: list[Client], tmp_path: Path
) -> None:
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "orbit-x.json").write_text(json.dumps({"name": "orbit-x", "tools": ["read"]}))
    new = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "session/new",
        "params": {"cwd": "/w", "mcpServers": [], "_meta": {"kiro": {"modeId": "orbit-x"}}},
    }
    messages = [{"direction": "in", "message": new}]
    client = start(clients, tmp_path, messages=messages, agents_dir=str(agents))
    client.send(new)

    eventually_sync(lambda: len(client.received()) == 1)

    assert client.calls()[0]["configs"] == {"orbit-x": {"name": "orbit-x", "tools": ["read"]}}


def test_at_the_transcript_s_end_the_fake_stays_until_sent_sigterm(
    clients: list[Client], tmp_path: Path
) -> None:
    hello = {"jsonrpc": "2.0", "method": "hello"}
    client = start(
        clients, tmp_path, messages=[{"direction": "in", "message": hello}], stderr="bye"
    )
    client.send(hello)
    client.send({"jsonrpc": "2.0", "method": "ignored"})
    eventually_sync(lambda: len(client.received()) == 2)

    assert client.process.poll() is None
    client.process.send_signal(signal.SIGTERM)
    assert client.wait() == (0, "bye")


def test_a_run_records_its_argv_pid_cwd_and_only_the_recorded_environment(
    clients: list[Client], tmp_path: Path
) -> None:
    workdir = tmp_path / "work"
    workdir.mkdir()
    inherited = {name: value for name, value in os.environ.items() if name not in RECORDED_ENV}
    env = {**inherited, "ORBIT_TEST_KEPT": "x", "ORBIT_TEST_UNRECORDED": "y"}
    client = Client(tmp_path, {}, cwd=workdir, env=env)
    clients.append(client)

    eventually_sync(lambda: len(client.calls()) == 1)

    call = client.calls()[0]
    assert call["argv"] == ["acp", "--trust"]
    assert call["cwd"] == str(workdir)
    assert call["pid"] == client.process.pid
    assert call["env"] == {"ORBIT_TEST_KEPT": "x"}


def hello(name: str) -> dict[str, Any]:
    """A notification the client sends, telling runs apart by ``name``."""
    return {"jsonrpc": "2.0", "method": "hello", "params": {"name": name}}


def test_runs_one_after_another_each_keep_their_own_record_in_start_order(
    clients: list[Client], tmp_path: Path
) -> None:
    for name in ("first", "second"):
        client = start(clients, tmp_path)
        client.send(hello(name))
        client.close()
        client.wait()

    calls = read_calls(tmp_path / "scenario.json")

    assert [call["pid"] for call in calls] == [client.process.pid for client in clients]
    assert [call["received"] for call in calls] == [[hello("first")], [hello("second")]]


def test_runs_alive_at_once_each_keep_their_own_record(
    clients: list[Client], tmp_path: Path
) -> None:
    first = start(clients, tmp_path)
    eventually_sync(lambda: len(first.calls()) == 1)
    second = start(clients, tmp_path)
    eventually_sync(lambda: len(second.calls()) == 2)
    first.send(hello("first"))
    second.send(hello("second"))
    first.send(hello("first again"))

    eventually_sync(lambda: sum(len(call["received"]) for call in first.calls()) == 3)

    assert [call["received"] for call in first.calls()] == [
        [hello("first"), hello("first again")],
        [hello("second")],
    ]


def test_configs_are_recorded_as_they_were_when_session_new_and_set_mode_arrived(
    clients: list[Client], tmp_path: Path
) -> None:
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "orbit-x.json").write_text(json.dumps({"name": "orbit-x", "tools": ["read"]}))
    new = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "session/new",
        "params": {"cwd": "/w", "mcpServers": [], "_meta": {"kiro": {"modeId": "orbit-x"}}},
    }
    set_mode = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "session/set_mode",
        "params": {"sessionId": "s", "modeId": "orbit-y"},
    }
    messages = [{"direction": "in", "message": new}, {"direction": "in", "message": set_mode}]
    client = start(clients, tmp_path, messages=messages, agents_dir=str(agents))
    client.send(new)
    eventually_sync(lambda: len(client.received()) == 1)
    (agents / "orbit-x.json").write_text(json.dumps({"name": "orbit-x", "tools": []}))
    (agents / "orbit-y.json").write_text(json.dumps({"name": "orbit-y", "tools": ["write"]}))
    client.send(set_mode)

    eventually_sync(lambda: len(client.received()) == 2)

    assert client.calls()[0]["configs"] == {
        "orbit-x": {"name": "orbit-x", "tools": ["read"]},
        "orbit-y": {"name": "orbit-y", "tools": ["write"]},
    }


def test_exit_at_the_transcript_s_end_exits_after_its_last_line_with_stdin_open(
    clients: list[Client], tmp_path: Path
) -> None:
    hello_message = hello("last")
    reply = {"jsonrpc": "2.0", "method": "goodbye", "params": {}}
    messages = [
        {"direction": "in", "message": hello_message},
        {"direction": "out", "message": reply},
    ]
    client = start(clients, tmp_path, messages=messages, exit_at=2, exit=4, stderr="done")
    client.send(hello_message)

    assert client.wait() == (4, "done")
    assert client.remaining() == [reply]
