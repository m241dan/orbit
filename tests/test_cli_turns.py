import asyncio
import contextlib
import os
import sys
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from pathlib import Path

import pytest

from orbit.agent.application.ports import (
    ContainerPlace,
    KilledForMemory,
    RunningProcess,
    SpawnOptions,
)
from orbit.agent.application.tasks import make_id
from orbit.agent.domain.cgroup_memory import MemoryEvents, ProcessEnding, tell_ending
from orbit.agent.external.cli_turns import (
    STDERR_TAIL,
    CliCommand,
    Conversations,
    Crashed,
    StderrTail,
    crashed,
    followed,
    started,
)
from orbit.protocol import AssistantMessage, Event, TurnFinished
from tests.process_checks import DETACHED, wait_until_gone
from tests.spawner_fakes import HereSpawner, spawn_running_here

HINT = "Is the CLI installed?"
END = "end"
READY = "import time; print('ready', flush=True); time.sleep(60)"
LEAVES_STDERR_OPEN = (
    "import subprocess, sys; "
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(5)'], "
    "stdout=subprocess.DEVNULL); "
    f"print({END!r})"
)


def python(tmp_path: Path, code: str) -> CliCommand:
    return CliCommand(
        (sys.executable, "-c", code),
        dict(os.environ),
        str(tmp_path),
        HINT,
        process_tag=make_id(),
        place=ContainerPlace("c1", str(tmp_path)),
    )


async def said(stdout: asyncio.StreamReader) -> AsyncIterator[Event]:
    async for raw in stdout:
        text = raw.decode().strip()
        if text == END:
            yield TurnFinished(turn_id="t", reason="completed")
        else:
            yield AssistantMessage(turn_id="t", text=text)


def crash(status: int, stderr: str, ending: ProcessEnding) -> Exception:
    return crashed("cli", status, stderr, ending)


async def turn(command: CliCommand) -> list[Event]:
    async with contextlib.AsyncExitStack() as stack:
        process = await started(stack, HereSpawner(), command, asyncio.subprocess.DEVNULL)
        return [event async for event in followed(process, said, crash)]


async def test_a_cli_finishing_the_turn_gives_its_events_whatever_it_exits_with(
    tmp_path: Path,
) -> None:
    code = f"import sys; print('hi'); print({END!r}); sys.exit(1)"
    assert await turn(python(tmp_path, code)) == [
        AssistantMessage(turn_id="t", text="hi"),
        TurnFinished(turn_id="t", reason="completed"),
    ]


async def test_a_cli_exiting_without_finishing_the_turn_crashes_with_its_stderr(
    tmp_path: Path,
) -> None:
    code = "import sys; print('hi'); sys.stderr.write('Invalid API key\\n'); sys.exit(1)"
    with pytest.raises(Crashed, match=r"^Invalid API key$"):
        await turn(python(tmp_path, code))


async def test_a_cli_exiting_early_without_stderr_crashes_naming_its_status(
    tmp_path: Path,
) -> None:
    with pytest.raises(Crashed, match=r"^cli exited with status 3$"):
        await turn(python(tmp_path, "import sys; sys.exit(3)"))


async def test_a_crash_whose_stderr_is_not_utf8_reports_it_with_replacements(
    tmp_path: Path,
) -> None:
    code = "import sys; sys.stderr.buffer.write(b'Bad \\xff key\\n'); sys.exit(1)"
    with pytest.raises(Crashed, match=r"^Bad \ufffd key$"):
        await turn(python(tmp_path, code))


async def test_a_crash_is_what_the_runner_makes_of_its_status_and_stderr(tmp_path: Path) -> None:
    def unreachable(status: int, stderr: str, ending: ProcessEnding) -> RuntimeError:
        return RuntimeError(f"status {status}, stderr {stderr!r}, {ending}")

    code = "import sys; sys.stderr.write('  gone  \\n'); sys.exit(4)"
    async with contextlib.AsyncExitStack() as stack:
        process = await started(
            stack,
            EndingSpawner("killed_for_memory"),
            python(tmp_path, code),
            asyncio.subprocess.DEVNULL,
        )
        with pytest.raises(RuntimeError, match=r"^status 4, stderr 'gone', killed_for_memory$"):
            [event async for event in followed(process, said, unreachable)]


class EndingSpawner:
    def __init__(self, ending: ProcessEnding) -> None:
        self.ending: ProcessEnding = ending

    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[RunningProcess]:
        return spawn_running_here(command, options, self.ending)


async def test_a_cli_killed_for_memory_without_finishing_raises_killed_for_memory(
    tmp_path: Path,
) -> None:
    code = "import sys; sys.stderr.write('out of memory'); sys.exit(137)"
    async with contextlib.AsyncExitStack() as stack:
        process = await started(
            stack,
            EndingSpawner("killed_for_memory"),
            python(tmp_path, code),
            asyncio.subprocess.DEVNULL,
        )
        with pytest.raises(KilledForMemory, match=r"^out of memory$"):
            [event async for event in followed(process, said, crash)]


async def test_a_cli_failing_while_another_process_was_oom_killed_crashes_with_its_stderr(
    tmp_path: Path,
) -> None:
    code = "import sys; sys.stderr.write('Request failed'); sys.exit(1)"
    ending = tell_ending(MemoryEvents(oom_kill=0), MemoryEvents(oom_kill=1), 1)
    async with contextlib.AsyncExitStack() as stack:
        process = await started(
            stack, EndingSpawner(ending), python(tmp_path, code), asyncio.subprocess.DEVNULL
        )
        with pytest.raises(Crashed, match=r"^Request failed$"):
            [event async for event in followed(process, said, crash)]


@pytest.mark.parametrize(
    ("ending", "stderr", "raised", "message"),
    [
        ("exited", "", Crashed, "cli exited with status 137"),
        ("exited", "boom", Crashed, "boom"),
        ("killed_for_memory", "", KilledForMemory, "cli was killed for memory"),
        ("killed_for_memory", "boom", KilledForMemory, "boom"),
    ],
)
def test_a_crash_is_killed_for_memory_only_when_the_process_ended_so(
    ending: ProcessEnding, stderr: str, raised: type[Exception], message: str
) -> None:
    error = crashed("cli", 137, stderr, ending)

    assert (type(error), str(error)) == (raised, message)


async def test_a_crash_carries_only_the_tail_of_a_stderr_longer_than_the_bound(
    tmp_path: Path,
) -> None:
    code = (
        "import sys; sys.stderr.write('x' * (4 << 20)); sys.stderr.write('the end\\n'); sys.exit(1)"
    )
    with pytest.raises(Crashed) as raised:
        await turn(python(tmp_path, code))
    message = str(raised.value)
    assert message.endswith("the end")
    assert len(message.encode()) == STDERR_TAIL - 1


def fed(data: bytes) -> asyncio.StreamReader:
    reader = asyncio.StreamReader()
    reader.feed_data(data)
    reader.feed_eof()
    return reader


async def test_a_stderr_tail_keeps_the_last_bytes_within_its_bound() -> None:
    tail = StderrTail(limit=4)
    await tail.drain(fed(b"  abcdefgh  "))
    assert tail.read() == "gh"


async def test_a_stderr_tail_shorter_than_its_bound_keeps_it_all_stripped() -> None:
    tail = StderrTail(limit=64)
    await tail.drain(fed(b"  Bad \xff key\n"))
    assert tail.read() == "Bad \ufffd key"


async def test_a_stderr_tail_of_no_reader_is_empty() -> None:
    tail = StderrTail()
    await tail.drain(None)
    assert tail.read() == ""


async def test_a_missing_cli_fails_to_start_with_the_runners_hint(tmp_path: Path) -> None:
    missing = str(tmp_path / "no-such-cli")
    with pytest.raises(RuntimeError) as raised:
        place = ContainerPlace("c1", str(tmp_path))
        await turn(
            CliCommand((missing,), {}, str(tmp_path), HINT, process_tag=make_id(), place=place)
        )
    assert not isinstance(raised.value, Crashed)
    assert str(raised.value) == f"Could not start {missing!r}: no such program. {HINT}"


async def test_a_cli_with_no_directory_to_run_in_fails_to_start_saying_so(tmp_path: Path) -> None:
    gone = tmp_path / "gone"
    with pytest.raises(RuntimeError) as raised:
        await turn(python(gone, "pass"))
    assert str(raised.value) == (
        f"Could not start {sys.executable!r}: there's no directory {gone} to run it in."
    )


async def test_a_cli_started_with_its_stdin_piped_reads_what_its_sent(tmp_path: Path) -> None:
    code = f"import sys; print(sys.stdin.read()); print({END!r})"
    async with contextlib.AsyncExitStack() as stack:
        process = await started(
            stack, HereSpawner(), python(tmp_path, code), asyncio.subprocess.PIPE
        )
        assert process.stdin
        process.stdin.write(b"hello")
        process.stdin.close()
        events = [event async for event in followed(process, said, crash)]
    assert events[0] == AssistantMessage(turn_id="t", text="hello")


class Running:
    def __init__(self, command: CliCommand) -> None:
        self.command = command
        self.process: RunningProcess | None = None
        self.printed = asyncio.Event()

    async def run(self) -> None:
        async with contextlib.AsyncExitStack() as stack:
            self.process = await started(
                stack, HereSpawner(), self.command, asyncio.subprocess.DEVNULL
            )
            async for _ in followed(self.process, self._said, crash):
                pass

    async def _said(self, stdout: asyncio.StreamReader) -> AsyncIterator[Event]:
        async for event in said(stdout):
            self.printed.set()
            yield event


async def test_cancelling_a_turn_stops_its_cli_and_its_stderr_reader(tmp_path: Path) -> None:
    running = Running(python(tmp_path, READY))
    before = asyncio.all_tasks()
    task = asyncio.create_task(running.run())
    await asyncio.wait_for(running.printed.wait(), timeout=5)
    [stderr] = asyncio.all_tasks() - before - {task}
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stderr.cancelled()
    assert running.process and running.process.returncode is not None


async def test_a_finished_turn_stops_reading_a_stderr_its_cli_left_open(tmp_path: Path) -> None:
    before = asyncio.all_tasks()
    events = await turn(python(tmp_path, LEAVES_STDERR_OPEN))
    assert events == [TurnFinished(turn_id="t", reason="completed")]
    assert asyncio.all_tasks() == before


async def test_a_finished_turn_has_stopped_its_stderr_reader_by_the_time_it_ends(
    tmp_path: Path,
) -> None:
    async with contextlib.AsyncExitStack() as stack:
        process = await started(
            stack, HereSpawner(), python(tmp_path, LEAVES_STDERR_OPEN), asyncio.subprocess.DEVNULL
        )
        before = asyncio.all_tasks()
        events = [event async for event in followed(process, said, crash)]
        assert asyncio.all_tasks() == before
    assert events == [TurnFinished(turn_id="t", reason="completed")]


async def test_a_turn_closed_mid_way_has_stopped_its_stderr_reader_by_the_time_it_ends(
    tmp_path: Path,
) -> None:
    async with contextlib.AsyncExitStack() as stack:
        process = await started(
            stack, HereSpawner(), python(tmp_path, READY), asyncio.subprocess.DEVNULL
        )
        before = asyncio.all_tasks()
        following = followed(process, said, crash)
        assert isinstance(following, AsyncGenerator)
        first = await asyncio.wait_for(anext(following), timeout=5)
        await following.aclose()
        assert asyncio.all_tasks() == before
    assert first == AssistantMessage(turn_id="t", text="ready")


async def test_a_cli_killed_mid_turn_leaves_nothing_it_started_running(tmp_path: Path) -> None:
    code = f"{DETACHED}; import os, signal; os.kill(os.getpid(), signal.SIGKILL)"
    events: list[Event] = []
    with pytest.raises(Crashed):
        async with contextlib.AsyncExitStack() as stack:
            process = await started(
                stack, HereSpawner(), python(tmp_path, code), asyncio.subprocess.DEVNULL
            )
            async for event in followed(process, said, crash):
                events.append(event)
    [sleeper] = events
    assert isinstance(sleeper, AssistantMessage)
    await wait_until_gone(int(sleeper.text))


def test_each_agent_resumes_the_session_its_own_turns_reported() -> None:
    conversations = Conversations()
    conversations.remember("agent-1", "session-1")
    conversations.remember("agent-2", "session-2")
    assert conversations.conversation("agent-1") == "session-1"
    assert conversations.conversation("agent-2") == "session-2"
    assert conversations.conversation("agent-3") is None


def test_a_later_turns_session_replaces_the_earlier_ones() -> None:
    conversations = Conversations()
    conversations.remember("agent-1", "session-1")
    conversations.remember("agent-1", "session-2")
    assert conversations.conversation("agent-1") == "session-2"


def test_a_turn_reporting_no_session_leaves_the_conversation_as_it_was() -> None:
    conversations = Conversations()
    conversations.set_conversation("agent-1", "saved")
    conversations.remember("agent-1", None)
    assert conversations.conversation("agent-1") == "saved"


def test_a_conversation_set_for_an_agent_is_resumed_and_can_be_dropped() -> None:
    conversations = Conversations()
    conversations.set_conversation("agent-1", "saved")
    assert conversations.conversation("agent-1") == "saved"
    conversations.set_conversation("agent-1", None)
    conversations.set_conversation("agent-1", None)
    assert conversations.conversation("agent-1") is None
