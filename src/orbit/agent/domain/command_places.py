from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal, assert_never

from orbit.agent.domain.command_endings import (
    CommandExited,
    CommandKilledForMemory,
    CommandRun,
    CommandTimedOut,
    CommandUnstarted,
    OutputFile,
)
from orbit.agent.domain.habitat_waits import MISSING_EXIT_STATUS, find_missing_program
from orbit.agent.domain.memory import name_memory_setting, word_memory_advice
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tool_arguments import read_number, read_string
from orbit.agent.domain.tools import NEEDS_HABITAT, RUN_COMMAND
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import WorkspaceLevel
from orbit.protocol.command_replies import word_exit_status
from orbit.wording import counted

CommandPlace = Literal["none", "shell", "pod"]

CommandStart = Literal["started", "unstarted"]

HabitatAsking = Literal["granted", "withheld"]

RUN_COMMAND_DEFAULT_TIMEOUT = timedelta(minutes=10)

RUN_COMMAND_MAX_TIMEOUT = timedelta(minutes=25)

RUN_COMMAND_ANSWER_LIMIT = timedelta(minutes=28)

MAX_COMMAND_CHARACTERS = 100_000

NO_POD_COMMANDS = f"Orbit can't run commands for this run, so {RUN_COMMAND} isn't available."

COMMAND_INTERRUPTED = "The run ended before the command finished."

COMMAND_RESTARTED = (
    "You ran out of memory and were restarted before the command finished; run it again if you"
    " still need it."
)


def is_pod_workspace(workspace_id: str, pod_commands: Collection[str]) -> bool:
    """Whether the shell-level roles of workspace ``workspace_id`` run their commands in Forge
    pods, as they do in a workspace ``pod_commands`` lists."""
    return workspace_id in pod_commands


def choose_command_place(
    level: WorkspaceLevel, workspace_id: str, pod_commands: Collection[str]
) -> CommandPlace:
    """How an agent at ``level`` in workspace ``workspace_id`` runs commands: not at all, in its
    own shell, or with ``run_command`` in a Forge pod, for a workspace ``pod_commands`` lists."""
    match level:
        case "none" | "read" | "write":
            return "none"
        case "shell":
            return "pod" if is_pod_workspace(workspace_id, pod_commands) else "shell"
        case _:
            assert_never(level)


def choose_launch_level(level: WorkspaceLevel, place: CommandPlace) -> WorkspaceLevel:
    return "write" if place == "pod" else level


def choose_launch_tools(place: CommandPlace | None) -> tuple[str, ...]:
    return (RUN_COMMAND,) if place == "pod" else ()


@dataclass(frozen=True)
class CommandRequest:
    command: str
    timeout: timedelta


@dataclass(frozen=True)
class CommandAnswer:
    text: str
    is_error: bool


def read_command_request(arguments: Mapping[str, Any]) -> CommandRequest | ArgumentsRefused:
    command = read_string(arguments, "command")
    if command is None or not command.strip():
        return ArgumentsRefused("command must be a shell command line.")
    if len(command) > MAX_COMMAND_CHARACTERS:
        return ArgumentsRefused(f"command must be at most {MAX_COMMAND_CHARACTERS} characters.")
    timeout = _read_timeout(arguments)
    if timeout is None:
        return ArgumentsRefused(f"timeout_minutes must be a whole number from 1 to {_MAX_MINUTES}.")
    return CommandRequest(command, timeout)


_DEFAULT_MINUTES = RUN_COMMAND_DEFAULT_TIMEOUT // timedelta(minutes=1)

_MAX_MINUTES = RUN_COMMAND_MAX_TIMEOUT // timedelta(minutes=1)


def _read_timeout(arguments: Mapping[str, Any]) -> timedelta | None:
    minutes = read_number(arguments, "timeout_minutes", _DEFAULT_MINUTES)
    if not (minutes.is_integer() and 1 <= minutes <= _MAX_MINUTES):
        return None
    return timedelta(minutes=minutes)


def word_command_answer(
    run: CommandRun, request: CommandRequest, asking: HabitatAsking
) -> CommandAnswer:
    match run.ending:
        case CommandExited() as exited:
            return _word_exited(exited, run.output_file, asking)
        case CommandKilledForMemory(output=output):
            killed = (
                "The command ran out of memory and was killed."
                f" {word_memory_advice(name_memory_setting('shell'), 'commands')}"
            )
            return CommandAnswer(killed + _word_output(output, run.output_file), is_error=True)
        case CommandTimedOut(output=output):
            minutes = counted(request.timeout // timedelta(minutes=1), "minute")
            timed_out = f"The command didn't finish within {minutes} and was stopped."
            return CommandAnswer(timed_out + _word_output(output, run.output_file), is_error=True)
        case CommandUnstarted(reason=reason):
            return CommandAnswer(f"The command couldn't start: {reason}", is_error=True)
        case unexpected:
            assert_never(unexpected)


def word_command_unanswered(start: CommandStart) -> CommandAnswer:
    minutes = RUN_COMMAND_ANSWER_LIMIT // timedelta(minutes=1)
    match start:
        case "started":
            text = f"The command was still running after {minutes} minutes, so Orbit stopped it."
        case "unstarted":
            text = (
                f"The command hadn't started after {minutes} minutes, waiting its turn for memory"
                " or for a check, so Orbit gave up on it."
            )
        case _:
            assert_never(start)
    return CommandAnswer(text, is_error=True)


def _word_output(output: str, output_file: OutputFile | None) -> str:
    shown = f"\n\n{output.rstrip()}" if output.strip() else " It printed nothing."
    if output_file is None:
        return shown
    return f"{shown}\n\nThe whole output is in {output_file.path}."


def _word_exited(
    exited: CommandExited, output_file: OutputFile | None, asking: HabitatAsking
) -> CommandAnswer:
    missing = _word_missing(exited, asking)
    output = _word_output(exited.output, output_file)
    return CommandAnswer(f"{word_exit_status(exited.status)}{missing}{output}", exited.status != 0)


def _word_missing(ending: CommandExited, asking: HabitatAsking) -> str:
    if asking == "withheld" or ending.status == 0:
        return ""
    program = find_missing_program(StepFailed(ending.output, ending.status), ())
    if program is None and ending.status != MISSING_EXIT_STATUS:
        return ""
    named = "A program it runs" if program is None else f"The program {program}"
    return f" {named} isn't in the habitat; if the task needs it, ask for it with {NEEDS_HABITAT}."
