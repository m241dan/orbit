from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from types import MappingProxyType
from typing import Literal, assert_never

from orbit.agent.domain.containers import BindMount, MountMode
from orbit.agent.domain.memory import MemoryHolding, choose_work_rank
from orbit.agent.domain.tools import RUN_COMMAND
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
    find_printed,
)
from orbit.protocol import COMMAND_WORK
from orbit.wording import join_ends, keep_ends

COMMAND_STEP = "command"

COMMAND_TMP = "/tmp"

COMMAND_VARIABLES: Mapping[str, str] = MappingProxyType({"XDG_CACHE_HOME": f"{COMMAND_TMP}/.cache"})

COMMAND_HOLDING = MemoryHolding(
    choose_work_rank("command"), "pod", "lends_nothing", work=COMMAND_WORK
)

COMMANDS_CLOSED = "The run has ended, so its commands can't run."

MAX_COMMAND_OUTPUT_BYTES = 30_000

OUTPUT_END_BYTES = MAX_COMMAND_OUTPUT_BYTES // 2

OUTPUT_LIMIT_NAME = f"{RUN_COMMAND} output limit"

_REDIRECTING_SCRIPT = 'output="$1"; shift; exec "$@" >"$output" 2>&1'


@dataclass(frozen=True)
class CommandExited:
    status: int
    output: str


@dataclass(frozen=True)
class CommandKilledForMemory:
    output: str


@dataclass(frozen=True)
class CommandTimedOut:
    output: str


@dataclass(frozen=True)
class CommandUnstarted:
    reason: str


CommandEnding = CommandExited | CommandKilledForMemory | CommandTimedOut | CommandUnstarted

CommandEndingName = Literal["exited", "timed_out", "killed_for_memory", "unstarted"]


@dataclass(frozen=True)
class CommandTimes:
    """How long a command waited for memory, took to start its container and ran until the
    container was removed."""

    waiting: timedelta
    starting: timedelta
    running: timedelta


@dataclass(frozen=True)
class OutputFile:
    """The path in a command's container of the file holding its whole output, and its size in
    bytes."""

    path: str
    size: int


@dataclass(frozen=True)
class CommandRun:
    """How a command ended, its output cut to :data:`MAX_COMMAND_OUTPUT_BYTES` with both ends
    kept, the times it took, and the file holding its whole output, if orbit could read it."""

    ending: CommandEnding
    times: CommandTimes
    output_file: OutputFile | None


@dataclass(frozen=True)
class FileEnds:
    """The first bytes of a file of ``size`` bytes and the last ones after them, which together
    hold it whole when their lengths add up to ``size``."""

    head: bytes
    tail: bytes
    size: int


def build_command_step(line: str) -> VerificationStep:
    return VerificationStep(COMMAND_STEP, ("sh", "-c", line))


def build_redirected_command(command: Sequence[str], output_path: str) -> tuple[str, ...]:
    """The command running ``command`` with its output and errors written to the file at
    ``output_path`` in its container, so none of it passes through orbit."""
    return ("sh", "-c", _REDIRECTING_SCRIPT, "sh", output_path, *command)


def end_command(outcome: StepOutcome) -> CommandEnding:
    match outcome:
        case StepPassed(output=output):
            return CommandExited(0, output)
        case StepFailed(output=output, exit_status=status):
            if status is None:
                return CommandUnstarted(output)
            return CommandExited(status, find_printed(outcome))
        case StepKilled():
            return CommandKilledForMemory(find_printed(outcome))
        case unexpected:
            assert_never(unexpected)


def name_command_ending(ending: CommandEnding) -> CommandEndingName:
    match ending:
        case CommandExited():
            return "exited"
        case CommandTimedOut():
            return "timed_out"
        case CommandKilledForMemory():
            return "killed_for_memory"
        case CommandUnstarted():
            return "unstarted"
        case unexpected:
            assert_never(unexpected)


def count_output_bytes(run: CommandRun) -> int | None:
    return None if run.output_file is None else run.output_file.size


def name_output_file(number: int) -> str:
    return f"orbit-output-{number}.txt"


def join_command_output(ends: FileEnds) -> str:
    cut = ends.size - len(ends.head) - len(ends.tail)
    if cut <= 0:
        return (ends.head + ends.tail).decode(errors="replace")
    return join_ends(ends.head, cut, ends.tail, OUTPUT_LIMIT_NAME)


def fill_command_output(ending: CommandEnding, ends: FileEnds | None) -> CommandEnding:
    """``ending`` with the output read from the ends of its file, or, without them, its own output
    cut to :data:`MAX_COMMAND_OUTPUT_BYTES`."""
    match ending:
        case CommandExited() | CommandKilledForMemory() | CommandTimedOut():
            output = (
                keep_ends(ending.output, MAX_COMMAND_OUTPUT_BYTES, OUTPUT_LIMIT_NAME)
                if ends is None
                else join_command_output(ends)
            )
            return replace(ending, output=output)
        case CommandUnstarted():
            return ending
        case unexpected:
            assert_never(unexpected)


def choose_command_mode(binds: Sequence[BindMount], root: str) -> MountMode:
    """How a command's container binds the run's checkout at ``root``: writable when the run's own
    bind of it is, read-only otherwise."""
    writable = any(bind.target == root and bind.mode == "writable" for bind in binds)
    return "writable" if writable else "read-only"


def name_command_tmp(run_id: str) -> str:
    return f"command-tmp-{run_id}"
