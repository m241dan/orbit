from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from types import MappingProxyType
from typing import Literal, assert_never

from orbit.agent.domain.containers import BindMount, MountMode
from orbit.agent.domain.memory import MemoryHolding, choose_work_rank
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
    find_printed,
)
from orbit.protocol import COMMAND_WORK

COMMAND_STEP = "command"

COMMAND_TMP = "/tmp"

COMMAND_VARIABLES: Mapping[str, str] = MappingProxyType({"XDG_CACHE_HOME": f"{COMMAND_TMP}/.cache"})

COMMAND_HOLDING = MemoryHolding(
    choose_work_rank("command"), "pod", "lends_nothing", work=COMMAND_WORK
)

COMMANDS_CLOSED = "The run has ended, so its commands can't run."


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
class CommandRun:
    """How a command ended, the times it took, and the path in its container of the file holding
    its whole output, if one was written."""

    ending: CommandEnding
    times: CommandTimes
    output_file: str | None


def build_command_step(line: str) -> VerificationStep:
    return VerificationStep(COMMAND_STEP, ("sh", "-c", line))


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


def find_command_output(ending: CommandEnding) -> str | None:
    match ending:
        case (
            CommandExited(output=output)
            | CommandKilledForMemory(output=output)
            | CommandTimedOut(output=output)
        ):
            return output
        case CommandUnstarted():
            return None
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


def count_output_bytes(ending: CommandEnding) -> int | None:
    output = find_command_output(ending)
    return None if output is None else len(output.encode())


def name_output_file(number: int) -> str:
    return f"orbit-output-{number}.txt"


def choose_command_mode(binds: Sequence[BindMount], root: str) -> MountMode:
    """How a command's container binds the run's checkout at ``root``: writable when the run's own
    bind of it is, read-only otherwise."""
    writable = any(bind.target == root and bind.mode == "writable" for bind in binds)
    return "writable" if writable else "read-only"


def name_command_tmp(run_id: str) -> str:
    return f"command-tmp-{run_id}"
