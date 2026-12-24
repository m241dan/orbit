import asyncio
import contextlib
import errno
import os
import signal
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from pathlib import Path
from typing import Any, assert_never

from orbit.execution.cancelling import shielded
from orbit.wording import word_os_error

STOP_GRACE = timedelta(seconds=2)

PROC = Path("/proc")

FIRST_TO_KILL = 1000

TAGS_VARIABLE = "ORBIT_PROCESS_TAGS"

SWEEP_ROUNDS = 10


class Reach(Enum):
    """How far stopping a program reaches: its process group, which misses what starts a session
    of its own, or also every process carrying the program's tag."""

    GROUP = "group"
    EVERYTHING_STARTED = "everything started"


class GroupStop(Enum):
    """When a block ending normally stops the program's process group: only while the program
    runs, or always, as one killed outright may leave what it started holding its pipes."""

    IF_RUNNING = "if running"
    ALWAYS = "always"


_MARK_IN_CHILD_THEN_EXEC = '{ echo "$2" > "$1"; } 2>/dev/null; shift 2; exec "$@"'

MARKING_SHELL = "/bin/sh"


@contextlib.asynccontextmanager
async def spawned(
    command: Sequence[str],
    *,
    reach: Reach = Reach.GROUP,
    tag: str | None = None,
    stop: GroupStop = GroupStop.IF_RUNNING,
    **options: Any,
) -> AsyncIterator[asyncio.subprocess.Process]:
    """Start ``command`` in a session of its own and yield it; when the block raises, or ends
    with the program running or ``stop`` of ``GroupStop.ALWAYS``, its process group is stopped
    and the program reaped, and with ``reach`` of ``Reach.EVERYTHING_STARTED`` whatever carries
    its tag, ``tag`` or a fresh one, is killed however the block ends.

    Raises ``OSError`` (such as ``FileNotFoundError``) when the program can't be started.
    """
    own_tag = _choose_tag(reach, tag)
    try:
        process = await _started(command, _add_tag(options, own_tag))
        try:
            yield process
        except BaseException:
            await _stop_group(process)
            raise
        if process.returncode is None or stop is GroupStop.ALWAYS:
            await _stop_group(process)
    finally:
        if own_tag is not None:
            await asyncio.to_thread(kill_tagged, own_tag)


def _choose_tag(reach: Reach, tag: str | None) -> str | None:
    if reach is not Reach.EVERYTHING_STARTED:
        return None
    return uuid.uuid4().hex if tag is None else tag


def _add_tag(options: Mapping[str, Any], tag: str | None) -> Mapping[str, Any]:
    if tag is None:
        return options
    env = os.environ if options.get("env") is None else options["env"]
    tags = " ".join([*env.get(TAGS_VARIABLE, "").split(), tag])
    return {**options, "env": {**env, TAGS_VARIABLE: tags}}


def kill_tagged(tag: str) -> None:
    for _ in range(SWEEP_ROUNDS):
        found = find_tagged(tag)
        if not found:
            return
        for pid in found:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)


def find_tagged(tag: str) -> frozenset[int]:
    try:
        names = os.listdir(PROC)
    except OSError:
        return frozenset()
    return frozenset(int(name) for name in _find_carrying(names, tag))


def _find_carrying(names: Sequence[str], tag: str) -> Iterator[str]:
    return (name for name in names if name.isdigit() and tag in _read_tags(PROC / name))


def _read_tags(process: Path) -> tuple[str, ...]:
    try:
        environ = (process / "environ").read_bytes()
    except OSError:
        return ()
    prefix = f"{TAGS_VARIABLE}=".encode()
    values = [
        entry.removeprefix(prefix) for entry in environ.split(b"\0") if entry.startswith(prefix)
    ]
    return tuple(b" ".join(values).decode(errors="replace").split())


async def _started(
    command: Sequence[str], options: Mapping[str, Any]
) -> asyncio.subprocess.Process:
    """If cancelled while starting, let the start finish and stop what it started before
    cancelling, even if cancelled again meanwhile."""
    start = asyncio.ensure_future(_start_first_to_kill(command, options))
    try:
        return await shielded(start)
    except asyncio.CancelledError:
        if start.exception() is None:
            await _stop_group(start.result())
        raise


async def _start_first_to_kill(
    command: Sequence[str], options: Mapping[str, Any]
) -> asyncio.subprocess.Process:
    _refuse_unrunnable(command, options)
    return await asyncio.create_subprocess_exec(
        *_wrap_in_marking(command), start_new_session=True, **options
    )


def run_first_to_kill(
    command: Sequence[str], *, timeout: timedelta | None = None, **options: Any
) -> subprocess.CompletedProcess[bytes]:
    """Run ``command`` to completion as ``subprocess.run`` would, in orbit's session. Raises
    ``OSError`` when the program can't be started, and ``subprocess.TimeoutExpired``, having
    killed it, when it outlasts ``timeout``."""
    _refuse_unrunnable(command, options)
    with subprocess.Popen(_wrap_in_marking(command), **options) as process:
        return _finish(process, command, timeout)


def _finish(
    process: subprocess.Popen[bytes], command: Sequence[str], timeout: timedelta | None
) -> subprocess.CompletedProcess[bytes]:
    seconds = None if timeout is None else timeout.total_seconds()
    try:
        output, errors = process.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise
    return subprocess.CompletedProcess(command, process.returncode, output, errors)


def _wrap_in_marking(command: Sequence[str]) -> tuple[str, ...]:
    score_file = str(PROC / "self" / "oom_score_adj")
    return (
        MARKING_SHELL,
        "-c",
        _MARK_IN_CHILD_THEN_EXEC,
        MARKING_SHELL,
        score_file,
        str(FIRST_TO_KILL),
        *command,
    )


def _refuse_unrunnable(command: Sequence[str], options: Mapping[str, Any]) -> None:
    program = command[0]
    candidates = _list_candidates(program, options.get("cwd"), options.get("env"))
    if any(candidate.is_file() and os.access(candidate, os.X_OK) for candidate in candidates):
        return
    number = errno.EACCES if any(each.exists() for each in candidates) else errno.ENOENT
    raise OSError(number, os.strerror(number), program)


def _list_candidates(
    program: str, cwd: Path | str | None, env: Mapping[str, str] | None
) -> tuple[Path, ...]:
    start = Path(cwd or ".")
    if "/" in program:
        return (start / program,)
    path = (os.environ if env is None else env).get("PATH", os.defpath)
    return tuple(start / directory / program for directory in path.split(os.pathsep))


async def _stop_group(process: asyncio.subprocess.Process) -> None:
    _signal_group(process.pid, signal.SIGTERM)
    try:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(process.wait(), STOP_GRACE.total_seconds())
    finally:
        _signal_group(process.pid, signal.SIGKILL)
        await process.wait()


def _signal_group(group: int, signal_number: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(group, signal_number)


async def run_process(
    command: Sequence[str],
    cwd: Path | str,
    *,
    stderr: int = asyncio.subprocess.STDOUT,
    env: Mapping[str, str] | None = None,
    reach: Reach = Reach.GROUP,
) -> tuple[int, bytes]:
    """Run ``command`` in ``cwd`` with no input, stopping it and what it started, as far as
    ``reach`` goes, if cancelled. Raises ``OSError`` when the program can't be started."""
    async with spawned(
        command,
        reach=reach,
        cwd=cwd,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=stderr,
    ) as process:
        output, _ = await process.communicate()
    assert process.returncode is not None
    return process.returncode, output


@dataclass(frozen=True)
class MissingDirectory:
    cwd: Path | str


@dataclass(frozen=True)
class MissingProgram:
    program: str


@dataclass(frozen=True)
class Unstartable:
    cwd: Path | str | None
    error: OSError


type StartFailure = MissingDirectory | MissingProgram | Unstartable


def classify_start_failure(
    command: Sequence[str], cwd: Path | str | None, error: OSError
) -> StartFailure:
    if cwd is not None and not Path(cwd).is_dir():
        return MissingDirectory(cwd)
    if isinstance(error, FileNotFoundError):
        return MissingProgram(command[0])
    return Unstartable(cwd, error)


def word_start_failure(
    command: Sequence[str], failure: StartFailure, *, missing_hint: str = ""
) -> str:
    program = command[0]
    match failure:
        case MissingDirectory(cwd):
            return f"Could not start {program!r}: there's no directory {cwd} to run it in."
        case MissingProgram():
            message = f"Could not start {program!r}: no such program."
            return f"{message} {missing_hint}" if missing_hint else message
        case Unstartable(cwd, error):
            return _unstartable(program, cwd, error)
        case _:
            assert_never(failure)


def find_unstarted_program(failure: StartFailure) -> str | None:
    return failure.program if isinstance(failure, MissingProgram) else None


def start_failure(
    command: Sequence[str], cwd: Path | str | None, error: OSError, *, missing_hint: str = ""
) -> str:
    failure = classify_start_failure(command, cwd, error)
    return word_start_failure(command, failure, missing_hint=missing_hint)


def _unstartable(program: str, cwd: Path | str | None, error: OSError) -> str:
    where = "" if cwd is None else f" in {cwd}"
    return f"Could not start {program!r}{where}: {word_os_error(error)}."


def process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError, OverflowError:
        return False
    return True
