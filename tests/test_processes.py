import asyncio
import os
import signal
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import ProcessScanFailed
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external import processes
from orbit.agent.external.processes import (
    GroupStop,
    MissingDirectory,
    MissingProgram,
    Reach,
    Unstartable,
    classify_start_failure,
    find_unstarted_program,
    list_tagged_processes,
    process_alive,
    run_first_to_kill,
    run_process,
    spawned,
    start_failure,
    word_start_failure,
)
from tests.process_checks import DETACHED, drop_shell_variables, gone, ordinary_score
from tests.waiting import eventually, eventually_awaited


async def test_returns_exit_status_and_combined_output(tmp_path: Path) -> None:
    code = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
    returncode, output = await run_process((sys.executable, "-c", code), tmp_path)
    assert returncode == 3
    assert sorted(output.decode().split()) == ["err", "out"]


async def test_stderr_can_be_discarded(tmp_path: Path) -> None:
    code = "import sys; print('out'); print('err', file=sys.stderr)"
    returncode, output = await run_process(
        (sys.executable, "-c", code), tmp_path, stderr=asyncio.subprocess.DEVNULL
    )
    assert returncode == 0
    assert output.decode().split() == ["out"]


async def test_runs_in_cwd_without_stdin(tmp_path: Path) -> None:
    code = "import os, sys; print(os.getcwd()); print(repr(sys.stdin.read()))"
    _, output = await run_process((sys.executable, "-c", code), tmp_path)
    assert output.decode().split() == [str(tmp_path.resolve()), "''"]


async def test_runs_in_the_environment_given(tmp_path: Path) -> None:
    code = "import os; print(os.environ.get('ORBIT_TEST_VAR'))"
    _, output = await run_process(
        (sys.executable, "-c", code), tmp_path, env={**os.environ, "ORBIT_TEST_VAR": "set"}
    )
    assert output.decode().strip() == "set"


async def test_missing_program_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        await run_process(("orbit-no-such-command",), tmp_path)


async def test_cancelling_kills_the_child(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    code = f"import os, time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(30)"
    task = asyncio.create_task(run_process((sys.executable, "-c", code), tmp_path))
    await eventually(lambda: pid_file.exists() and pid_file.read_text())
    pid = int(pid_file.read_text())
    task.cancel()
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=5)
    assert task.cancelled()
    with pytest.raises(ProcessLookupError):  # Killed and reaped: the pid is gone.
        os.kill(pid, 0)


async def recorded_line(path: Path) -> str:
    """The line written to ``path``, once it's whole."""
    await eventually(lambda: path.exists() and path.read_text().endswith("\n"))
    return path.read_text()


async def cancelled_grandchild(tmp_path: Path, script: str) -> int:
    """The pid of the grandchild ``script`` records in ``$PID_FILE``, once ``run_process``
    running it under ``sh`` has been cancelled."""
    pid_file = tmp_path / "pid"
    env = {**os.environ, "PID_FILE": str(pid_file)}
    task = asyncio.create_task(run_process(("sh", "-c", script), tmp_path, env=env))
    await recorded_line(pid_file)
    task.cancel()
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=5)
    assert task.cancelled()
    return int(pid_file.read_text())


async def test_cancelling_stops_what_the_child_started(tmp_path: Path) -> None:
    grandchild = await cancelled_grandchild(tmp_path, 'sleep 30 & echo $! > "$PID_FILE"; wait')
    assert await gone(grandchild)


async def test_cancelling_stops_what_the_child_started_after_the_child_exits(
    tmp_path: Path,
) -> None:
    pid_file = tmp_path / "pid"
    env = {**os.environ, "PID_FILE": str(pid_file)}
    # sh exits at once, but the sleep it backgrounds holds its stdout open.
    script = 'sleep 30 & echo $$ $! > "$PID_FILE"'
    task = asyncio.create_task(run_process(("sh", "-c", script), tmp_path, env=env))
    child, grandchild = map(int, (await recorded_line(pid_file)).split())
    assert await gone(child)
    task.cancel()
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=5)
    assert task.cancelled()
    assert await gone(grandchild)


async def test_a_failing_block_stops_the_group(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        async with spawned(("sleep", "30"), cwd=tmp_path) as process:
            raise ValueError
    assert process.returncode is not None


async def test_a_block_leaving_the_program_running_stops_it(tmp_path: Path) -> None:
    async with spawned(("sleep", "30"), cwd=tmp_path) as process:
        pass
    assert process.returncode is not None


async def started_grandchild(tmp_path: Path, stop: GroupStop) -> int:
    """The pid of the ``sleep`` a ``sh`` started under ``spawned`` with ``stop`` backgrounds
    without holding its pipes, once the block has ended normally after ``sh`` exited."""
    pid_file = tmp_path / "pid"
    env = {**os.environ, "PID_FILE": str(pid_file)}
    script = 'sleep 30 > /dev/null 2>&1 & echo $! > "$PID_FILE"'
    async with spawned(("sh", "-c", script), stop=stop, env=env) as process:
        await asyncio.wait_for(process.wait(), 5)
    return int(await recorded_line(pid_file))


async def test_a_block_ending_after_the_program_exited_stops_its_group_when_asked(
    tmp_path: Path,
) -> None:
    grandchild = await started_grandchild(tmp_path, GroupStop.ALWAYS)
    assert await gone(grandchild)


async def test_a_block_ending_after_the_program_exited_leaves_its_group_by_default(
    tmp_path: Path,
) -> None:
    grandchild = await started_grandchild(tmp_path, GroupStop.IF_RUNNING)
    try:
        assert process_alive(grandchild)
    finally:
        os.kill(grandchild, signal.SIGKILL)


async def test_cancelling_lets_the_child_exit_cleanly_on_sigterm(tmp_path: Path) -> None:
    script = 'trap "echo stopped > stopped; exit 0" TERM; sleep 30 & echo $! > "$PID_FILE"; wait'
    grandchild = await cancelled_grandchild(tmp_path, script)
    assert (tmp_path / "stopped").read_text() == "stopped\n"
    assert await gone(grandchild)


async def test_a_group_ignoring_sigterm_is_killed_after_the_grace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(processes, "STOP_GRACE", timedelta(seconds=0.1))
    script = 'trap "" TERM; sleep 30 & echo $! > "$PID_FILE"; wait'
    grandchild = await cancelled_grandchild(tmp_path, script)
    assert await gone(grandchild)


def gated_start(
    monkeypatch: pytest.MonkeyPatch, gate: asyncio.Event, *, fails: bool
) -> asyncio.Event:
    """Make starting a program hold until ``gate`` is set, as a busy loop can, after the
    program is running; then fail with ``FileNotFoundError`` if ``fails``. Returns the event
    set once a start is held."""
    start = asyncio.create_subprocess_exec
    held = asyncio.Event()

    async def gated(*command: str, **options: Any) -> asyncio.subprocess.Process:
        process = await start(*command, **options)
        held.set()
        await gate.wait()
        if fails:
            raise FileNotFoundError(command[0])
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", gated)
    return held


async def test_cancelling_while_starting_stops_what_the_child_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = asyncio.Event()
    gated_start(monkeypatch, gate, fails=False)
    pid_file = tmp_path / "pid"
    env = {**os.environ, "PID_FILE": str(pid_file)}
    script = 'sleep 30 & echo $! > "$PID_FILE"; wait'
    task = asyncio.create_task(run_process(("sh", "-c", script), tmp_path, env=env))
    grandchild = int(await recorded_line(pid_file))
    task.cancel()
    await asyncio.sleep(0)
    gate.set()
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=5)
    assert task.cancelled()
    assert await gone(grandchild)


async def test_cancelling_again_while_starting_still_stops_what_the_child_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = asyncio.Event()
    gated_start(monkeypatch, gate, fails=False)
    pid_file = tmp_path / "pid"
    env = {**os.environ, "PID_FILE": str(pid_file)}
    script = 'sleep 30 & echo $! > "$PID_FILE"; wait'
    task = asyncio.create_task(run_process(("sh", "-c", script), tmp_path, env=env))
    grandchild = int(await recorded_line(pid_file))
    # A second cancellation, as from a timeout and a task group together, or at shutdown,
    # lands while the cancel path waits for the held start.
    for _ in range(2):
        task.cancel()
        await asyncio.sleep(0)
    gate.set()
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=5)
    assert task.cancelled()
    assert await gone(grandchild)


async def test_cancelling_a_start_that_then_fails_stays_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = asyncio.Event()
    held = gated_start(monkeypatch, gate, fails=True)
    task = asyncio.create_task(run_process(("true",), tmp_path))
    await eventually(held.is_set)
    task.cancel()
    await asyncio.sleep(0)
    gate.set()
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=5)
    assert task.cancelled()


def test_this_process_is_alive() -> None:
    assert process_alive(os.getpid())


def test_a_process_that_has_exited_is_not_alive() -> None:
    process = subprocess.Popen([sys.executable, "-c", ""])
    process.wait()
    assert not process_alive(process.pid)


def test_another_users_process_is_not_taken_as_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(pid: int, signal: int) -> None:
        raise PermissionError(pid)

    monkeypatch.setattr(os, "kill", refused)
    assert not process_alive(1)


def test_a_process_id_too_large_for_one_is_not_alive() -> None:
    assert not process_alive(2**64)


def test_a_start_failure_names_a_missing_program(tmp_path: Path) -> None:
    error = FileNotFoundError(2, "No such file or directory")
    assert start_failure(("orbit-x", "-v"), tmp_path, error) == (
        "Could not start 'orbit-x': no such program."
    )


def test_a_start_failure_for_a_missing_program_ends_with_the_hint(tmp_path: Path) -> None:
    error = FileNotFoundError(2, "No such file or directory")
    assert start_failure(("orbit-x",), tmp_path, error, missing_hint="Install it.") == (
        "Could not start 'orbit-x': no such program. Install it."
    )


def test_a_start_failure_names_a_missing_directory_not_the_program(tmp_path: Path) -> None:
    missing = tmp_path / "gone"
    error = FileNotFoundError(2, "No such file or directory")
    assert start_failure(("orbit-x",), missing, error, missing_hint="Install it.") == (
        f"Could not start 'orbit-x': there's no directory {missing} to run it in."
    )


def test_a_start_failure_names_a_file_given_as_the_directory(tmp_path: Path) -> None:
    file = tmp_path / "file"
    file.write_text("")
    error = NotADirectoryError(20, "Not a directory")
    assert start_failure(("orbit-x",), file, error) == (
        f"Could not start 'orbit-x': there's no directory {file} to run it in."
    )


def test_a_start_failure_names_a_permission_error(tmp_path: Path) -> None:
    error = PermissionError(13, "Permission denied")
    assert start_failure(("orbit-x",), tmp_path, error, missing_hint="Install it.") == (
        f"Could not start 'orbit-x' in {tmp_path}: Permission denied."
    )


def test_a_start_failure_without_a_strerror_gives_the_error_itself(tmp_path: Path) -> None:
    assert start_failure(("orbit-x",), tmp_path, OSError("exec format")) == (
        f"Could not start 'orbit-x' in {tmp_path}: exec format."
    )


def test_a_missing_program_is_worded_and_named_from_one_classification(tmp_path: Path) -> None:
    command = ("orbit-x", "-v")
    failure = classify_start_failure(command, tmp_path, FileNotFoundError(2, "No such file"))
    assert failure == MissingProgram("orbit-x")
    assert word_start_failure(command, failure) == "Could not start 'orbit-x': no such program."
    assert find_unstarted_program(failure) == "orbit-x"


def test_a_missing_directory_is_worded_with_no_missing_program(tmp_path: Path) -> None:
    missing = tmp_path / "gone"
    failure = classify_start_failure(("orbit-x",), missing, FileNotFoundError(2, "No such file"))
    assert failure == MissingDirectory(missing)
    assert word_start_failure(("orbit-x",), failure, missing_hint="Install it.") == (
        f"Could not start 'orbit-x': there's no directory {missing} to run it in."
    )
    assert find_unstarted_program(failure) is None


def test_a_permission_error_is_worded_by_its_strerror_with_no_missing_program(
    tmp_path: Path,
) -> None:
    error = PermissionError(13, "Permission denied")
    failure = classify_start_failure(("orbit-x",), tmp_path, error)
    assert failure == Unstartable(tmp_path, error)
    assert word_start_failure(("orbit-x",), failure) == (
        f"Could not start 'orbit-x' in {tmp_path}: Permission denied."
    )
    assert find_unstarted_program(failure) is None


def test_classifying_a_start_failure_looks_at_the_directory_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    looks: list[Path] = []
    real_is_dir = Path.is_dir

    def counted(path: Path, **kwargs: Any) -> bool:
        looks.append(path)
        return real_is_dir(path, **kwargs)

    monkeypatch.setattr(Path, "is_dir", counted)
    classify_start_failure(("orbit-x",), tmp_path, FileNotFoundError(2, "No such file"))
    assert looks == [tmp_path]


def test_a_start_failure_in_this_processs_directory_names_no_directory() -> None:
    error = PermissionError(13, "Permission denied")
    assert (
        start_failure(("orbit-x",), None, error) == "Could not start 'orbit-x': Permission denied."
    )
    assert start_failure(("orbit-x",), None, FileNotFoundError(2, "No such file")) == (
        "Could not start 'orbit-x': no such program."
    )


LINUX_ONLY = pytest.mark.skipif(not Path("/proc/self/oom_score_adj").exists(), reason="Linux only")


@LINUX_ONLY
async def test_run_process_marks_the_process_first_to_kill(tmp_path: Path) -> None:
    returncode, output = await run_process(("cat", "/proc/self/oom_score_adj"), tmp_path)
    assert (returncode, output.decode().strip()) == (0, "1000")


@LINUX_ONLY
async def test_what_the_process_starts_at_once_is_first_to_kill(tmp_path: Path) -> None:
    # The trailing command makes sh fork cat rather than exec it.
    script = "cat /proc/self/oom_score_adj; true"
    returncode, output = await run_process(("sh", "-c", script), tmp_path)
    assert (returncode, output.decode().strip()) == (0, "1000")


@LINUX_ONLY
async def test_spawned_marks_the_process_first_to_kill(tmp_path: Path) -> None:
    async with spawned(
        (sys.executable, "-c", "import sys; sys.stdin.read()"),
        stdin=asyncio.subprocess.PIPE,
    ) as process:
        score = Path(f"/proc/{process.pid}/oom_score_adj")
        await eventually(lambda: score.read_text().strip() == "1000")
        assert process.stdin is not None
        process.stdin.close()
        await process.wait()


@LINUX_ONLY
async def test_marking_leaves_orbits_own_score_alone(tmp_path: Path) -> None:
    before = Path("/proc/self/oom_score_adj").read_text()
    await run_process(("true",), tmp_path)
    assert Path("/proc/self/oom_score_adj").read_text() == before


def open_descriptors() -> list[str]:
    """The descriptors this process has open."""
    return sorted(os.listdir("/proc/self/fd"))


@LINUX_ONLY
async def test_starting_leaves_no_descriptor_open_in_orbit(tmp_path: Path) -> None:
    await run_process(("true",), tmp_path)  # Anything the loop opens once, on first use.
    before = open_descriptors()
    await run_process(("true",), tmp_path)
    assert open_descriptors() == before


@LINUX_ONLY
async def test_a_failed_start_leaves_no_descriptor_open_in_orbit(tmp_path: Path) -> None:
    await run_process(("true",), tmp_path)  # Anything the loop opens once, on first use.
    before = open_descriptors()
    with pytest.raises(FileNotFoundError):
        await run_process(("orbit-no-such-command",), tmp_path)
    assert open_descriptors() == before


@LINUX_ONLY
async def test_a_start_failing_in_orbit_leaves_no_descriptor_open(tmp_path: Path) -> None:
    await run_process(("true",), tmp_path)  # Anything the loop opens once, on first use.
    before = open_descriptors()
    with pytest.raises(FileNotFoundError):
        await run_process(("true",), tmp_path / "missing")
    assert open_descriptors() == before


@LINUX_ONLY
async def test_the_program_gets_the_descriptors_a_plain_start_would(tmp_path: Path) -> None:
    command = ("ls", "/proc/self/fd")
    plain = subprocess.run(
        command,
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=True,
        start_new_session=True,
    )
    _, output = await run_process(command, tmp_path)
    assert output == plain.stdout


@LINUX_ONLY
async def test_spawned_yields_a_long_lived_program_at_once() -> None:
    # cat runs until its input closes, which the finally does even if entering hangs.
    input_end, feed_end = os.pipe()
    entered = asyncio.Event()

    async def enter_then_wait() -> None:
        async with spawned(("cat",), stdin=input_end, stdout=asyncio.subprocess.DEVNULL) as process:
            entered.set()
            await process.wait()

    waiting = asyncio.ensure_future(enter_then_wait())
    try:
        await eventually(entered.is_set)
    finally:
        os.close(feed_end)
        await waiting
        os.close(input_end)


async def test_without_proc_the_program_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(processes, "PROC", tmp_path / "no-proc")
    assert await run_process(("echo", "ran"), tmp_path) == (0, b"ran\n")
    assert not (tmp_path / "no-proc").exists()


@LINUX_ONLY
async def test_the_program_ignores_the_signals_a_plain_start_would(tmp_path: Path) -> None:
    command = ("grep", "SigIgn", "/proc/self/status")
    plain = subprocess.run(command, capture_output=True, check=True, start_new_session=True)
    _, output = await run_process(command, tmp_path)
    assert output == plain.stdout


async def test_an_unset_lc_ctype_stays_unset_in_the_c_locale(tmp_path: Path) -> None:
    env = {"PATH": os.environ["PATH"], "LANG": "C"}
    _, output = await run_process(("env",), tmp_path, env=env)
    seen = dict(line.split("=", 1) for line in output.decode().split())
    assert drop_shell_variables(seen) == env


async def test_a_given_lc_ctype_reaches_the_program(tmp_path: Path) -> None:
    env = {"PATH": os.environ["PATH"], "LC_CTYPE": "C"}
    _, output = await run_process(("env",), tmp_path, env=env)
    assert "LC_CTYPE=C" in output.decode().split()


async def test_a_missing_program_is_told_as_today(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError) as raised:
        await run_process(("orbit-no-such-command", "-v"), tmp_path)
    assert raised.value.filename == "orbit-no-such-command"
    assert start_failure(("orbit-no-such-command",), tmp_path, raised.value) == (
        "Could not start 'orbit-no-such-command': no such program."
    )


async def test_spawning_a_missing_program_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        async with spawned(("orbit-no-such-command",)):
            pass


async def test_a_missing_directory_is_told_as_today(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    with pytest.raises(FileNotFoundError) as raised:
        await run_process(("true",), missing)
    assert start_failure(("true",), missing, raised.value) == (
        f"Could not start 'true': there's no directory {missing} to run it in."
    )


async def test_a_program_that_cant_be_run_raises_its_error(tmp_path: Path) -> None:
    program = tmp_path / "not-executable"
    program.write_text("echo hi\n")
    with pytest.raises(PermissionError) as raised:
        await run_process((str(program),), tmp_path)
    assert start_failure((str(program),), tmp_path, raised.value) == (
        f"Could not start {str(program)!r} in {tmp_path}: Permission denied."
    )


async def test_a_directory_named_as_the_program_cant_be_run(tmp_path: Path) -> None:
    with pytest.raises(PermissionError) as raised:
        await run_process((str(tmp_path),), tmp_path)
    assert raised.value.filename == str(tmp_path)


async def test_a_program_is_searched_for_on_the_path_it_is_started_with(tmp_path: Path) -> None:
    program = tmp_path / "bin" / "orbit-only-here"
    program.parent.mkdir()
    program.write_text("#!/bin/sh\necho found\n")
    program.chmod(0o755)
    env = {"PATH": f"{tmp_path / 'empty'}:{program.parent}"}
    assert await run_process(("orbit-only-here",), tmp_path, env=env) == (0, b"found\n")
    with pytest.raises(FileNotFoundError):
        await run_process(("orbit-only-here",), tmp_path, env={"PATH": str(tmp_path)})


async def test_a_program_on_the_path_but_not_executable_cant_be_run(tmp_path: Path) -> None:
    (tmp_path / "orbit-only-here").write_text("echo hi\n")
    with pytest.raises(PermissionError):
        await run_process(("orbit-only-here",), tmp_path, env={"PATH": str(tmp_path)})


async def test_a_program_named_by_a_relative_path_is_found_from_its_directory(
    tmp_path: Path,
) -> None:
    program = tmp_path / "tool"
    program.write_text("#!/bin/sh\necho here\n")
    program.chmod(0o755)
    assert await run_process(("./tool",), tmp_path) == (0, b"here\n")


async def test_a_program_without_a_path_to_search_is_looked_for_where_the_system_does(
    tmp_path: Path,
) -> None:
    assert await run_process(("true",), tmp_path, env={}) == (0, b"")


# Running a program to completion, blocking


@LINUX_ONLY
def test_running_blocking_marks_the_process_first_to_kill(tmp_path: Path) -> None:
    script = "cat /proc/self/oom_score_adj; true"
    with ordinary_score():
        result = run_first_to_kill(("sh", "-c", script), cwd=tmp_path, stdout=subprocess.PIPE)
    assert (result.returncode, result.stdout.decode().strip()) == (0, "1000")


def test_running_blocking_passes_exit_status_and_output_through(tmp_path: Path) -> None:
    code = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
    result = run_first_to_kill(
        (sys.executable, "-c", code),
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert (result.args, result.returncode, result.stdout, result.stderr) == (
        (sys.executable, "-c", code),
        3,
        b"out\n",
        b"err\n",
    )


def test_running_blocking_a_missing_program_raises_naming_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError) as raised:
        run_first_to_kill(("orbit-no-such-command", "-v"), cwd=tmp_path)
    assert raised.value.filename == "orbit-no-such-command"


@LINUX_ONLY
def test_running_blocking_leaves_no_descriptor_open_in_orbit(tmp_path: Path) -> None:
    before = open_descriptors()
    run_first_to_kill(("true",), cwd=tmp_path)
    with pytest.raises(FileNotFoundError):
        run_first_to_kill(("orbit-no-such-command",), cwd=tmp_path)
    assert open_descriptors() == before


@LINUX_ONLY
def test_running_blocking_failing_in_orbit_leaves_no_descriptor_open(tmp_path: Path) -> None:
    run_first_to_kill(("true",), cwd=tmp_path)
    before = open_descriptors()
    with pytest.raises(FileNotFoundError):
        run_first_to_kill(("true",), cwd=tmp_path / "missing")
    assert open_descriptors() == before


def test_running_blocking_past_the_timeout_kills_the_program_and_raises(tmp_path: Path) -> None:
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_first_to_kill(
            ("sleep", "30"),
            cwd=tmp_path,
            stdout=subprocess.PIPE,
            timeout=timedelta(milliseconds=100),
        )
    # Unkilled, the program would hold the call until its sleep of 30 seconds ends.
    assert time.monotonic() - started < 10


def test_running_blocking_past_a_timedelta_timeout_leaves_the_program_killed(
    tmp_path: Path,
) -> None:
    pid_file = tmp_path / "pid"
    script = f"echo $$ > {pid_file}; exec sleep 30"
    with pytest.raises(subprocess.TimeoutExpired):
        run_first_to_kill(("sh", "-c", script), cwd=tmp_path, timeout=timedelta(seconds=1))
    assert not process_alive(int(pid_file.read_text()))


# Stopping everything a program started, what left its process group included


async def test_stopping_the_group_leaves_what_left_it(tmp_path: Path) -> None:
    _, output = await run_process((sys.executable, "-c", DETACHED), tmp_path)
    sleeper = int(output)
    try:
        assert process_alive(sleeper)
    finally:
        os.kill(sleeper, signal.SIGKILL)


async def test_stopping_everything_started_stops_what_left_the_group(tmp_path: Path) -> None:
    command = (sys.executable, "-c", DETACHED)
    _, output = await run_process(command, tmp_path, reach=Reach.EVERYTHING_STARTED)
    assert await gone(int(output))


async def test_cancelling_with_everything_started_stops_what_left_the_group(
    tmp_path: Path,
) -> None:
    pid_file = tmp_path / "pid"
    code = (
        f"{DETACHED}; open({str(pid_file)!r}, 'w').write(f'{{sleeper.pid}}\\n'); "
        "import time; time.sleep(30)"
    )
    task = asyncio.create_task(
        run_process((sys.executable, "-c", code), tmp_path, reach=Reach.EVERYTHING_STARTED)
    )
    sleeper = int(await recorded_line(pid_file))
    task.cancel()
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=5)
    assert task.cancelled()
    assert await gone(sleeper)


async def test_a_program_started_under_tags_keeps_them_beside_its_own(tmp_path: Path) -> None:
    code = f"import os; print(os.environ[{processes.TAGS_VARIABLE!r}])"
    env = {**os.environ, processes.TAGS_VARIABLE: "outer"}
    _, output = await run_process(
        (sys.executable, "-c", code), tmp_path, env=env, reach=Reach.EVERYTHING_STARTED
    )
    outer, own = output.decode().split()
    assert (outer, len(own)) == ("outer", 32)


async def test_a_program_started_under_no_tags_carries_only_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(processes.TAGS_VARIABLE, raising=False)
    code = f"import os; print(os.environ[{processes.TAGS_VARIABLE!r}])"
    _, output = await run_process(
        (sys.executable, "-c", code), tmp_path, reach=Reach.EVERYTHING_STARTED
    )
    assert len(output.decode().split()) == 1


async def test_stopping_the_group_tags_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(processes.TAGS_VARIABLE, raising=False)
    code = f"import os; print(os.environ.get({processes.TAGS_VARIABLE!r}))"
    assert await run_process((sys.executable, "-c", code), tmp_path) == (0, b"None\n")


async def test_without_proc_everything_started_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(processes, "PROC", tmp_path / "no-proc")
    result = await run_process(("echo", "ran"), tmp_path, reach=Reach.EVERYTHING_STARTED)
    assert result == (0, b"ran\n")


async def test_a_given_tag_is_carried_and_what_it_started_is_killed(tmp_path: Path) -> None:
    code = f"import os; print(os.environ[{processes.TAGS_VARIABLE!r}].split()[-1]); {DETACHED}"
    async with spawned(
        (sys.executable, "-c", code),
        reach=Reach.EVERYTHING_STARTED,
        tag="t",
        stdout=asyncio.subprocess.PIPE,
    ) as process:
        output, _ = await process.communicate()
    tag, sleeper = output.decode().split()
    assert tag == "t"
    assert await gone(int(sleeper))


async def test_a_tagged_process_is_listed_until_it_is_killed(tmp_path: Path) -> None:
    env = {**os.environ, processes.TAGS_VARIABLE: "listed-tag"}
    sleeper = subprocess.Popen(["sleep", "30"], env=env)
    try:
        # Popen returns once exec is under way, before the kernel fills in the new environment.
        await eventually_awaited(lambda: list_tagged_processes("listed-tag"))
        listed = await list_tagged_processes("listed-tag")
        assert [identity.pid for identity in listed] == [sleeper.pid]
        assert all(identity.start_ticks > 0 for identity in listed)
    finally:
        sleeper.kill()
        sleeper.wait()
    assert await list_tagged_processes("listed-tag") == frozenset()


async def test_a_process_whose_start_time_cant_be_read_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for pid in (11, 12, 13):
        write_environ(tmp_path, pid, b"ORBIT_PROCESS_TAGS=mine\0")
    (tmp_path / "11" / "stat").write_text(f"11 (a) b) S {' '.join(['7'] * 18)} 4321 0\n")
    (tmp_path / "12" / "stat").write_text("12 (short) S 1\n")
    monkeypatch.setattr(processes, "PROC", tmp_path)
    assert await list_tagged_processes("mine") == frozenset({ProcessIdentity(11, 4321)})


async def test_listing_without_proc_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processes, "PROC", tmp_path / "no-proc")
    with pytest.raises(ProcessScanFailed):
        await list_tagged_processes("mine")


def write_environ(proc: Path, pid: int, environ: bytes | None) -> None:
    """Show process ``pid`` under ``proc``, with ``environ`` as its environment, or with none
    to read when it's ``None``, as for another user's process."""
    (proc / str(pid)).mkdir(parents=True)
    if environ is not None:
        (proc / str(pid) / "environ").write_bytes(environ)


def test_only_processes_carrying_the_tag_itself_are_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_environ(tmp_path, 11, b"A=1\0ORBIT_PROCESS_TAGS=outer mine\0B=2\0")
    write_environ(tmp_path, 12, b"ORBIT_PROCESS_TAGS=minefield other\0")
    write_environ(tmp_path, 13, None)
    write_environ(tmp_path, 14, b"A=mine\0")
    (tmp_path / "self").mkdir()
    monkeypatch.setattr(processes, "PROC", tmp_path)
    assert processes.find_tagged("mine") == frozenset({11})


def test_killing_what_carries_a_tag_stops_looking_after_its_rounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exited = subprocess.Popen([sys.executable, "-c", ""])
    exited.wait()
    looks: list[str] = []

    def always_found(tag: str) -> frozenset[int]:
        looks.append(tag)
        return frozenset({exited.pid})

    monkeypatch.setattr(processes, "find_tagged", always_found)
    processes.kill_tagged("mine")
    assert looks == ["mine"] * processes.SWEEP_ROUNDS
