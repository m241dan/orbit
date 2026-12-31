import asyncio
from collections.abc import Collection
from typing import Any

from orbit.agent.application.agent_trace import trace_command
from orbit.agent.application.desk import RunCommands, refuse_arguments
from orbit.agent.application.ports import Reply
from orbit.agent.domain.command_endings import CommandRun
from orbit.agent.domain.command_places import (
    NO_POD_COMMANDS,
    RUN_COMMAND_ANSWER_LIMIT,
    CommandAnswer,
    CommandRequest,
    CommandStart,
    HabitatAsking,
    read_command_request,
    word_command_answer,
    word_command_unanswered,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tools import NEEDS_HABITAT
from orbit.execution.racing import Interrupted, run_unless


class _CommandStart:
    def __init__(self) -> None:
        self.start: CommandStart = "unstarted"

    def note(self) -> None:
        self.start = "started"


type CommandCall = tuple[RunCommands, CommandRequest]


def read_command_call(
    arguments: dict[str, Any], commands: RunCommands | None
) -> CommandCall | Reply:
    """The command a ``run_command`` call with ``arguments`` asks for, run with ``commands``, or
    the reply refusing it."""
    request = read_command_request(arguments)
    if isinstance(request, ArgumentsRefused):
        return refuse_arguments(request)
    if commands is None:
        return Reply(NO_POD_COMMANDS, is_error=True)
    return commands, request


def find_habitat_asking(granted: Collection[str]) -> HabitatAsking:
    return "granted" if NEEDS_HABITAT in granted else "withheld"


async def answer_command(
    call: CommandCall, asking: HabitatAsking, lock: asyncio.Lock
) -> CommandAnswer:
    """The answer to ``call``'s request, run with its commands once ``lock`` is free, or word
    that it went unanswered once :data:`RUN_COMMAND_ANSWER_LIMIT` passes first."""
    commands, request = call
    start = _CommandStart()
    raced = await run_unless(
        _run_in_turn(commands, request, start, lock),
        _wait_out_answer(commands),
    )
    if isinstance(raced, Interrupted):
        return word_command_unanswered(start.start)
    return word_command_answer(raced.result, request, asking)


async def _wait_out_answer(commands: RunCommands) -> None:
    await commands.sleep(RUN_COMMAND_ANSWER_LIMIT)


async def _run_in_turn(
    commands: RunCommands, request: CommandRequest, start: _CommandStart, lock: asyncio.Lock
) -> CommandRun:
    async with lock:
        running = commands.commands.run(request.command, request.timeout, start.note)
        return await trace_command(commands.telemetry, running)
