import hashlib
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from orbit.agent.domain.background_findings import (
    FINDING_SUFFIX,
    FINDINGS_FOLDER,
    MAX_FINDING_KEY_CHARACTERS,
)
from orbit.agent.domain.background_tests import BACKGROUND_SECONDS_VARIABLE
from orbit.agent.domain.mounts import KEPT_TARGET
from orbit.wording import word_os_error

BROKEN_EXIT = 1
MISSING_COMMAND_EXIT = 127
OUTPUT_LINES_KEPT = 20
KEY_HASH_LENGTH = 10
MAX_BUDGET_DIGITS = 9
KEY_UNSAFE = re.compile(r"[^a-z0-9]+")
BAD_BUDGET = f"{BACKGROUND_SECONDS_VARIABLE} isn't a whole number of seconds."


@dataclass(frozen=True)
class Finished:
    code: int
    output: str


@dataclass(frozen=True)
class TimedOut:
    pass


@dataclass(frozen=True)
class Broken:
    reason: str
    output: str = ""


@dataclass(frozen=True)
class Ran:
    output: str


@dataclass(frozen=True)
class Stopping:
    signal: signal.Signals
    grace: timedelta


type CommandResult = Finished | TimedOut
type Clock = Callable[[], timedelta]


def parse_budget(value: str | None) -> timedelta | None:
    if value is None or not (value.isascii() and value.isdigit()):
        return None
    if len(value) > MAX_BUDGET_DIGITS or int(value) == 0:
        return None
    return timedelta(seconds=int(value))


def make_key(name: str, details: Sequence[str]) -> str:
    digest = hashlib.sha256("\n".join((name, *details)).encode()).hexdigest()[:KEY_HASH_LENGTH]
    slug = KEY_UNSAFE.sub("-", name.lower()).strip("-")
    room = MAX_FINDING_KEY_CHARACTERS - KEY_HASH_LENGTH - 1
    kept = slug if len(slug) <= room else slug[-room:].partition("-")[2]
    return f"{kept}-{digest}" if kept else digest


def trim_output(output: str) -> str:
    return "\n".join(output.splitlines()[-OUTPUT_LINES_KEPT:])


def word_broken(reason: str, output: str) -> str:
    return "\n".join(part for part in (reason, trim_output(output)) if part)


def find_kept(arguments: Sequence[str]) -> Path:
    return Path(arguments[0]) if arguments else Path(KEPT_TARGET)


def find_findings(kept: Path) -> Path:
    return kept / FINDINGS_FOLDER


def find_sibling_command(name: str) -> str:
    return str(Path(sys.executable).with_name(name))


def run_entry[T](
    arguments: Sequence[str],
    environ: Mapping[str, str],
    start: Callable[[Path, timedelta], T],
    word_outcome: Callable[[T], str],
    find_exit_code: Callable[[T], int],
) -> int:
    """Read the round's length from ``environ`` and its kept folder from ``arguments``, run
    ``start`` with them, print its outcome's words and return its exit code; a bad length
    prints :data:`BAD_BUDGET` and returns :data:`BROKEN_EXIT` without starting."""
    budget = parse_budget(environ.get(BACKGROUND_SECONDS_VARIABLE))
    if budget is None:
        print(BAD_BUDGET, flush=True)
        return BROKEN_EXIT
    outcome = start(find_kept(arguments), budget)
    print(word_outcome(outcome), flush=True)
    return find_exit_code(outcome)


def run_process(
    command: Sequence[str],
    cwd: Path,
    timeout: timedelta,
    environ: Mapping[str, str] | None,
    stopping: Stopping,
) -> CommandResult:
    """Run ``command`` in a session of its own; past ``timeout``, stop its whole process group
    as ``stopping`` says and return :class:`TimedOut`."""
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=environ,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
    except OSError as error:
        return Finished(
            MISSING_COMMAND_EXIT, f"Couldn't start {command[0]}: {word_os_error(error)}"
        )
    try:
        output, _ = process.communicate(timeout=timeout.total_seconds())
    except subprocess.TimeoutExpired:
        stop_group(process, stopping)
        return TimedOut()
    return Finished(process.returncode, output)


def stop_group(process: subprocess.Popen[str], stopping: Stopping) -> None:
    with suppress(ProcessLookupError):
        os.killpg(process.pid, stopping.signal)
    try:
        process.communicate(timeout=stopping.grace.total_seconds())
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.communicate()


class GitFailed(Exception):
    def __init__(self, command: str, first_line: str) -> None:
        super().__init__(f"git {command} failed: {first_line}")
        self.first_line = first_line


def run_in(root: Path, command: Sequence[str]) -> int:
    return subprocess.run(command, cwd=root, check=False).returncode


def read_git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise GitFailed(args[0], next(iter(result.stderr.splitlines()), ""))
    return result.stdout


def read_monotonic() -> timedelta:
    return timedelta(seconds=time.monotonic())


def write_atomically(file: Path, text: str) -> None:
    temporary = file.with_name(f".{file.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(file)


def write_finding(folder: Path, key: str, text: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    write_atomically(folder / f"{key}{FINDING_SUFFIX}", text)


def delete_findings(folder: Path, keys: Iterable[str]) -> None:
    for key in keys:
        (folder / f"{key}{FINDING_SUFFIX}").unlink(missing_ok=True)
