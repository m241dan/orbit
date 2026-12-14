"""Running a program to completion, and never leaving it, or what it started, behind."""

import asyncio
import contextlib
import os
import signal
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from pathlib import Path
from typing import Any, assert_never

from orbit.agent.application.ports import ContainerPlace, Place, ProcessScanFailed, SpawnOptions
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.execution.cancelling import shielded

# How long a stopped program's process group has to exit after SIGTERM before it's SIGKILLed.
STOP_GRACE = timedelta(seconds=2)

# Where Linux shows each process, its OOM killer score adjustment among them.
PROC = Path("/proc")

# The highest score adjustment, making a process the OOM killer's first choice.
FIRST_TO_KILL = 1000

# The environment variable holding the tags of the programs a process descends from, space
# separated: every process inherits it, whatever session or parent it ends up in.
TAGS_VARIABLE = "ORBIT_PROCESS_TAGS"

# Where a process's start time, in clock ticks since boot, is among the fields of its
# /proc/<pid>/stat that follow its name: the 22nd field of all, the 3rd being the first after it.
START_TICKS_FIELD = 22 - 3

# Passes a sweep makes at most, each killing what the last pass's victims started meanwhile.
SWEEP_ROUNDS = 10


class Reach(Enum):
    """How far stopping a program reaches: its process ``GROUP``, which holds what it starts
    unless that starts a session of its own, as an agent's shell tool does for each command;
    or ``EVERYTHING_STARTED``, which also kills every process carrying the program's tag."""

    GROUP = "group"
    EVERYTHING_STARTED = "everything started"


class GroupStop(Enum):
    """When a block ending normally stops the program's process group: ``IF_RUNNING``, only
    while the program still runs; or ``ALWAYS``, also when the program has exited, as one
    killed outright may leave what it started running and holding its pipes."""

    IF_RUNNING = "if running"
    ALWAYS = "always"


# Run by the interpreter orbit runs on, in the child, in place of each program: it makes itself
# the OOM killer's first choice, so nothing the program starts can escape the score, then execs
# the program, reporting the errno to the report pipe if that fails. It undoes what starting
# Python changed that would outlive the exec: the signals it ignores, and LC_CTYPE, which it
# sets when coercing the C locale. Its arguments: the score file, the score, the report pipe's
# descriptor, LC_CTYPE as given ("=" and its value, or "" for unset) and the command.
_MARK_THEN_EXEC = """\
import os, signal, sys
score_file, score, report, lc_ctype = sys.argv[1:5]
try:
    with open(score_file, "w") as file:
        file.write(score)
except OSError:
    pass
for ignored in (signal.SIGPIPE, signal.SIGXFSZ):
    signal.signal(ignored, signal.SIG_DFL)
if lc_ctype:
    os.environ["LC_CTYPE"] = lc_ctype[1:]
else:
    os.environ.pop("LC_CTYPE", None)
os.set_inheritable(int(report), False)
try:
    os.execvp(sys.argv[5], sys.argv[5:])
except OSError as error:
    os.write(int(report), str(error.errno).encode())
    os._exit(127)
"""


@contextlib.asynccontextmanager
async def spawned(
    command: Sequence[str],
    *,
    reach: Reach = Reach.GROUP,
    tag: str | None = None,
    stop: GroupStop = GroupStop.IF_RUNNING,
    **options: Any,
) -> AsyncIterator[asyncio.subprocess.Process]:
    """Start ``command`` in a session of its own, passing ``options`` to
    ``asyncio.create_subprocess_exec``, and yield it. If the block raises (is cancelled, say),
    its whole process group is stopped, even if the program itself has exited and only what it
    started is left, and the program is reaped before this exits. If the block ends normally
    with the program still running, or with ``stop`` of ``GroupStop.ALWAYS``, the same
    happens. With ``reach`` of
    ``Reach.EVERYTHING_STARTED``, whatever the program started that is still running then is
    killed too, however the block ends: it's told by the tag it carries, ``tag`` if given, else a
    fresh one.

    Raises ``OSError`` (such as ``FileNotFoundError``) when the program can't be started.
    """
    own_tag = _choose_tag(reach, tag)
    try:
        process = await _started(command, _add_tag(options, own_tag))
        try:
            yield process
        except BaseException:
            # The program may have exited while what it started lives on, holding its pipes open.
            await _stop_group(process)
            raise
        if process.returncode is None or stop is GroupStop.ALWAYS:
            await _stop_group(process)
    finally:
        # A program killed outright, by the OOM killer say, leaves what it started running.
        if own_tag is not None:
            await asyncio.to_thread(kill_tagged, own_tag)


class HostSpawner:
    """Starts commands on the host, each in a session of its own, as :func:`spawned` does with
    ``Reach.EVERYTHING_STARTED``: an agent's shell tool starts each command in a session of its
    own, so stopping one kills everything it started."""

    def spawn(
        self, command: Sequence[str], place: Place, options: SpawnOptions
    ) -> contextlib.AbstractAsyncContextManager[asyncio.subprocess.Process]:
        """``command`` started on the host as :class:`~orbit.agent.application.ports.Spawner`
        says.

        Raises ``OSError`` when the program can't start, or when ``place`` is a container, as
        no habitat runtime is wired to start a command in one.
        """
        if isinstance(place, ContainerPlace):
            raise OSError(
                f"No habitat runtime is wired to start a command in container"
                f" {place.container_id} at {place.cwd}"
            )
        return spawned(
            command,
            reach=Reach.EVERYTHING_STARTED,
            tag=options.process_tag,
            env=options.env,
            cwd=options.cwd,
            stdin=options.stdin,
            stdout=options.stdout,
            stderr=options.stderr,
            limit=options.limit,
        )


def _choose_tag(reach: Reach, tag: str | None) -> str | None:
    """The tag a program started with ``reach`` carries: ``tag`` if given, else a fresh one,
    for ``Reach.EVERYTHING_STARTED``; none for ``Reach.GROUP``."""
    if reach is not Reach.EVERYTHING_STARTED:
        return None
    return uuid.uuid4().hex if tag is None else tag


def _add_tag(options: Mapping[str, Any], tag: str | None) -> Mapping[str, Any]:
    """``options`` with ``tag`` added to the tags in their environment (this process's when
    they give none), or ``options`` as they are when ``tag`` is ``None``."""
    if tag is None:
        return options
    env = os.environ if options.get("env") is None else options["env"]
    tags = " ".join([*env.get(TAGS_VARIABLE, "").split(), tag])
    return {**options, "env": {**env, TAGS_VARIABLE: tags}}


def kill_tagged(tag: str) -> None:
    """Kill every process carrying ``tag``, looking again after each pass for what its victims
    started meanwhile, for up to ``SWEEP_ROUNDS`` passes. The group stop has given the program
    its grace already, so what is left gets none."""
    for _ in range(SWEEP_ROUNDS):
        found = find_tagged(tag)
        if not found:
            return
        for pid in found:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)


def find_tagged(tag: str) -> frozenset[int]:
    """The processes whose environment carries ``tag``; none where /proc can't be listed."""
    try:
        names = os.listdir(PROC)
    except OSError:
        return frozenset()
    return frozenset(int(name) for name in _find_carrying(names, tag))


async def list_tagged_processes(tag: str) -> frozenset[ProcessIdentity]:
    """The live processes whose environment carries ``tag``, each by its pid and start time;
    those that vanish or can't be read meanwhile are left out.

    Raises :class:`ProcessScanFailed` when /proc can't be listed."""
    return await asyncio.to_thread(_list_tagged, tag)


def _list_tagged(tag: str) -> frozenset[ProcessIdentity]:
    """The processes whose environment carries ``tag``, as :func:`list_tagged_processes` says.

    Raises :class:`ProcessScanFailed` when /proc can't be listed."""
    try:
        names = os.listdir(PROC)
    except OSError as error:
        raise ProcessScanFailed(f"Couldn't list {PROC}: {error.strerror or error}") from None
    identities = (_read_identity(name) for name in _find_carrying(names, tag))
    return frozenset(identity for identity in identities if identity is not None)


def _find_carrying(names: Sequence[str], tag: str) -> Iterator[str]:
    """The ``names`` in /proc that are processes whose environment carries ``tag``."""
    return (name for name in names if name.isdigit() and tag in _read_tags(PROC / name))


def _read_identity(name: str) -> ProcessIdentity | None:
    """The process /proc shows as ``name``, by its pid and start time; none when its stat
    can't be read, as when it's gone."""
    try:
        stat = (PROC / name / "stat").read_text()
    except OSError:
        return None
    # The name, in parentheses, may hold spaces and parentheses itself.
    fields = stat.rpartition(")")[2].split()
    try:
        return ProcessIdentity(int(name), int(fields[START_TICKS_FIELD]))
    except IndexError, ValueError:
        return None


def _read_tags(process: Path) -> tuple[str, ...]:
    """The tags in the environment of the process /proc shows at ``process``; none when it
    can't be read, as when the process is gone or another user's."""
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
    """``command`` started in a session of its own with ``options``. If cancelled while
    starting, the start is let finish and what it started is stopped before cancelling, even
    if cancelled again meanwhile."""
    # Cancelling the start itself would kill only the program, leaving what it started.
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
    """``command`` started in a session of its own with ``options``, having made itself the OOM
    killer's first choice before the program runs, where ``oom_score_adj`` can be written.

    Raises ``OSError`` (such as ``FileNotFoundError``) when the program can't be started."""
    # A server running out of memory should lose a build or an agent, not orbit itself. The
    # score is set in the child, as the score is inherited at fork: set from orbit after the
    # start, what the program had started meanwhile would escape it, and the pid might be reused.
    # An interpreter start (about 9ms) is the price; preexec_fn isn't safe with threads.
    with _marked(command, options) as marked:
        process = await asyncio.create_subprocess_exec(
            *marked.command, start_new_session=True, **marked.options
        )
        report = await asyncio.to_thread(marked.read_report)
    if not report:
        return process
    await process.wait()
    raise _build_exec_error(command, report)


def run_first_to_kill(
    command: Sequence[str], *, timeout: timedelta | None = None, **options: Any
) -> subprocess.CompletedProcess[bytes]:
    """Run ``command`` to completion, as ``subprocess.run`` would with ``options`` and
    ``timeout``, having made it the OOM killer's first choice before the program runs, as
    :func:`spawned` does; for callers that aren't async. It stays in orbit's session.

    Raises ``OSError`` (such as ``FileNotFoundError``) when the program can't be started, and
    ``subprocess.TimeoutExpired``, having killed it, when it outlasts ``timeout``."""
    with _marked(command, options) as marked:
        process = subprocess.Popen(marked.command, **marked.options)
        report = marked.read_report()
    with process:
        if report:
            process.wait()
            raise _build_exec_error(command, report)
        return _finish(process, command, timeout)


@dataclass(frozen=True)
class _Marked:
    """What starts a program marked first to kill: ``command`` and ``options`` to start it
    with, passing on the write end of the pipe its exec failure is reported to, whose read end
    is ``read_end``; ``close_writer`` closes orbit's copy of the write end, once."""

    command: tuple[str, ...]
    options: Mapping[str, Any]
    read_end: int
    close_writer: Callable[[], None]

    def read_report(self) -> bytes:
        """What the started program reports of a failed exec: an errno, or nothing once it
        has exec'd. Closes orbit's copy of the write end first, so the read can end."""
        self.close_writer()
        return _read_to_end(self.read_end)


@contextlib.contextmanager
def _marked(command: Sequence[str], options: Mapping[str, Any]) -> Iterator[_Marked]:
    """The arguments that start ``command`` with ``options``, marked first to kill and reporting
    a failed exec to a pipe, whose ends are both closed when the block ends, however it ends."""
    read_end, write_end = os.pipe()
    with contextlib.ExitStack() as ends:
        ends.callback(os.close, read_end)
        writer = ends.enter_context(contextlib.ExitStack())
        writer.callback(os.close, write_end)
        yield _Marked(
            command=_wrap_in_marking(command, write_end, options.get("env")),
            options={**options, "pass_fds": (write_end,)},
            read_end=read_end,
            close_writer=writer.close,
        )


def _finish(
    process: subprocess.Popen[bytes], command: Sequence[str], timeout: timedelta | None
) -> subprocess.CompletedProcess[bytes]:
    """What ``process``, running ``command``, exits with and prints, given ``timeout``; killed,
    as ``subprocess.run`` kills it, when it outlasts it.

    Raises ``subprocess.TimeoutExpired`` when it does."""
    seconds = None if timeout is None else timeout.total_seconds()
    try:
        output, errors = process.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise
    return subprocess.CompletedProcess(command, process.returncode, output, errors)


def _build_exec_error(command: Sequence[str], report: bytes) -> OSError:
    """The error for ``command``'s program failing to exec, with the errno in ``report``."""
    errno = int(report)
    return OSError(errno, os.strerror(errno), command[0])


def _wrap_in_marking(
    command: Sequence[str], report: int, env: Mapping[str, str] | None
) -> tuple[str, ...]:
    """``command`` run through ``_MARK_THEN_EXEC``, reporting a failed exec to descriptor
    ``report``, in ``env`` (this process's environment when ``None``)."""
    lc_ctype = (os.environ if env is None else env).get("LC_CTYPE")
    return (
        sys.executable,
        "-I",
        "-S",
        "-c",
        _MARK_THEN_EXEC,
        str(PROC / "self" / "oom_score_adj"),
        str(FIRST_TO_KILL),
        str(report),
        "" if lc_ctype is None else f"={lc_ctype}",
        *command,
    )


def _read_to_end(descriptor: int) -> bytes:
    """What's written to pipe ``descriptor`` until every writer has closed it."""
    chunks = iter(lambda: os.read(descriptor, 64), b"")
    return b"".join(chunks)


async def _stop_group(process: asyncio.subprocess.Process) -> None:
    """Ask ``process``'s group to stop, kill it after a grace period, and reap ``process``."""
    _signal_group(process.pid, signal.SIGTERM)
    try:
        # wait() also waits for the pipes to close, which a lingering grandchild holds open.
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(process.wait(), STOP_GRACE.total_seconds())
    finally:
        _signal_group(process.pid, signal.SIGKILL)
        await process.wait()


def _signal_group(group: int, signal_number: int) -> None:
    """Send ``signal_number`` to process group ``group``, if it still has any processes."""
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
    """Run ``command`` in ``cwd`` with no input, in this process's environment or ``env``;
    returns its exit status and its stdout (with stderr, by default). If cancelled, the
    process and those it started are stopped before this returns, as far as ``reach`` goes.

    Raises ``OSError`` (such as ``FileNotFoundError``) when the program can't be started.
    """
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
    """A program couldn't start because the directory ``cwd`` it was to run in isn't one."""

    cwd: Path | str


@dataclass(frozen=True)
class MissingProgram:
    """A program couldn't start because ``program`` isn't there."""

    program: str


@dataclass(frozen=True)
class Unstartable:
    """A program couldn't start in ``cwd`` (this process's own directory when ``None``), which
    is there, for another reason: ``error``."""

    cwd: Path | str | None
    error: OSError


type StartFailure = MissingDirectory | MissingProgram | Unstartable


def classify_start_failure(
    command: Sequence[str], cwd: Path | str | None, error: OSError
) -> StartFailure:
    """The kind of failure ``command`` met starting in ``cwd`` (this process's own directory
    when ``None``) with ``error``, looking at the directory once."""
    # A missing directory raises FileNotFoundError too, so it's told apart by looking.
    if cwd is not None and not Path(cwd).is_dir():
        return MissingDirectory(cwd)
    if isinstance(error, FileNotFoundError):
        return MissingProgram(command[0])
    return Unstartable(cwd, error)


def word_start_failure(
    command: Sequence[str], failure: StartFailure, *, missing_hint: str = ""
) -> str:
    """The message for ``command`` failing to start with ``failure``. ``missing_hint`` follows
    it when the program is missing."""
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
    """The program a start failed for want of, as ``failure`` says; none when the directory
    was missing, or it failed otherwise."""
    return failure.program if isinstance(failure, MissingProgram) else None


def start_failure(
    command: Sequence[str], cwd: Path | str | None, error: OSError, *, missing_hint: str = ""
) -> str:
    """The message for ``command`` failing to start in ``cwd`` (this process's own directory
    when ``None``) with ``error``: whether the directory or the program is missing, else what
    ``error`` says. ``missing_hint`` follows it when the program is missing."""
    failure = classify_start_failure(command, cwd, error)
    return word_start_failure(command, failure, missing_hint=missing_hint)


def _unstartable(program: str, cwd: Path | str | None, error: OSError) -> str:
    """The message for ``program`` failing to start in ``cwd``, which is there, with ``error``."""
    where = "" if cwd is None else f" in {cwd}"
    return f"Could not start {program!r}{where}: {error.strerror or error}."


def process_alive(pid: int) -> bool:
    """Whether the process ``pid`` is running as this user."""
    try:
        os.kill(pid, 0)
    except OSError, OverflowError:  # Gone, another user's, or no process id at all.
        return False
    return True
