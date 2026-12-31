import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from typing import assert_never

from orbit.agent.application.container_memory import ContainerMemory, HoldMemory
from orbit.agent.application.container_steps import AddedVariables, ContainerSite, StepImages
from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import (
    Checkouts,
    ContainerPlace,
    Publish,
    RunStep,
    StepRunner,
    TreeFailed,
)
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.domain.command_endings import (
    COMMAND_HOLDING,
    COMMAND_TMP,
    COMMAND_VARIABLES,
    COMMANDS_CLOSED,
    OUTPUT_END_BYTES,
    CommandEnding,
    CommandRun,
    CommandTimedOut,
    CommandTimes,
    CommandUnstarted,
    FileEnds,
    OutputFile,
    build_command_step,
    choose_command_mode,
    end_command,
    fill_command_output,
    name_command_tmp,
    name_output_file,
)
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.step_images import DigestSteps, StepImage, StepsRefused, add_step_binds
from orbit.agent.domain.verification import StepOutcome, VerificationStep
from orbit.execution import ignore_change
from orbit.execution.cancelling import waited_out
from orbit.execution.racing import Interrupted, run_unless
from orbit.execution.sleeping import Sleep
from orbit.protocol import GIT_FAILED, ErrorOccurred

NO_TIME = timedelta()


@dataclass(frozen=True)
class CommandSite:
    """What every run's commands share: the workspace's step ``images``, the ``run_step`` a check
    step runs through, the ``publish`` of a workroom left over, the ``clock`` their times are read
    from and the ``sleep`` their timeouts wait through."""

    images: StepImages
    run_step: StepRunner
    publish: Publish
    clock: Clock
    sleep: Sleep


@dataclass(frozen=True)
class CommandsRun:
    """The run whose commands these are: its id ``run_id``, its ``place``, the check ``image`` it
    chose, and the ``hold`` of a command's memory."""

    run_id: str
    place: RunPlace
    image: StepImage
    hold: HoldMemory


def hold_command_memory(
    memory: ContainerMemory, group: str, member: str, asker: str | None
) -> HoldMemory:
    """Hold a command's memory at ``memory`` as a Forge pod's that lends nothing, for ``asker``."""
    return partial(memory.hold, group, member, asker, holding=COMMAND_HOLDING)


class _TimedOut(Exception):
    pass


@dataclass(frozen=True)
class _Line:
    command: str
    timeout: timedelta
    on_start: Callable[[], None]


class _Stopwatch:
    def __init__(self) -> None:
        self.started: datetime | None = None


@dataclass(frozen=True)
class _Unmade:
    pass


@dataclass(frozen=True)
class _Made:
    path: str


@dataclass(frozen=True)
class _Closed:
    pass


_Workroom = _Unmade | _Made | _Closed


class PodCommands:
    """A run's commands, each run with ``sh -c`` in a fresh container from the run's check image,
    beside the run's checkout, writable when the run's is, and one /tmp workroom kept for every
    command of the run until :meth:`close`."""

    def __init__(self, site: CommandSite, run: CommandsRun) -> None:
        self._site = site
        self._run = run
        self._images = site.images.make_command_images()
        self._env = self._images.make_run_env()
        self._mode = choose_command_mode(run.place.binds, run.place.root)
        self._workroom: _Workroom = _Unmade()
        self._making = asyncio.Lock()
        self._count = 0

    def use_image(self, image: StepImage) -> None:
        """Run the run's next commands from ``image``, which the run holds till it ends."""
        self._run = replace(self._run, image=image)

    async def run(
        self, command: str, timeout: timedelta, on_start: Callable[[], None] = ignore_change
    ) -> CommandRun:
        """How the command line ``command`` came out, its container stopped and removed once its
        shell exits or ``timeout`` after it started, however it ends, its memory held only from
        just before its container starts until it's removed; ``on_start`` is called as its shell
        starts."""
        asked = self._site.clock()
        match self._run.image:
            case StepsRefused(message=message):
                return self._end_unstarted(message, asked)
            case DigestSteps() as image:
                return await self._run_from(image, _Line(command, timeout, on_start), asked)
            case unexpected:
                assert_never(unexpected)

    async def _run_from(self, image: DigestSteps, line: _Line, asked: datetime) -> CommandRun:
        self._count += 1
        number = self._count
        try:
            workroom = await self._enter_workroom()
        except TreeFailed as error:
            return self._end_unstarted(str(error), asked)
        if workroom is None:
            return self._end_unstarted(COMMANDS_CLOSED, asked)
        stopwatch = _Stopwatch()
        name = name_output_file(number)
        output_path = f"{COMMAND_TMP}/{name}"
        tmp = add_step_binds(image, (BindMount(workroom, COMMAND_TMP, "writable"),))
        runner = self._images.make_runner(
            self._wrap_in_time(stopwatch, line, output_path),
            tmp,
            self._mode,
            self._env,
            AddedVariables(others=COMMAND_VARIABLES),
        )
        step = build_command_step(line.command)
        async with self._run.hold(self._images.memory):
            held = self._site.clock()
            ending = await _end(runner, step, self._run.place.root)
        times = self._measure(asked, held, stopwatch.started)
        if isinstance(ending, CommandUnstarted):
            return CommandRun(ending, times, None)
        ends = await self._read_ends(workroom, name)
        output_file = None if ends is None else OutputFile(output_path, ends.size)
        return CommandRun(fill_command_output(ending, ends), times, output_file)

    def _wrap_in_time(self, stopwatch: _Stopwatch, line: _Line, output_path: str) -> StepRunner:
        async def run_in_time(
            step: VerificationStep, root: str, place: ContainerPlace
        ) -> StepOutcome:
            stopwatch.started = self._site.clock()
            line.on_start()
            raced = await run_unless(
                _await(self._site.run_step(step, root, replace(place, output_file=output_path))),
                _await(self._site.sleep(line.timeout)),
            )
            if isinstance(raced, Interrupted):
                raise _TimedOut
            return raced.result

        return run_in_time

    def _measure(self, asked: datetime, held: datetime, started: datetime | None) -> CommandTimes:
        ended = self._site.clock()
        if started is None:
            return CommandTimes(held - asked, ended - held, NO_TIME)
        return CommandTimes(held - asked, started - held, ended - started)

    def _end_unstarted(self, reason: str, asked: datetime) -> CommandRun:
        waited = self._site.clock() - asked
        return CommandRun(CommandUnstarted(reason), CommandTimes(waited, NO_TIME, NO_TIME), None)

    async def _enter_workroom(self) -> str | None:
        async with self._making:
            match self._workroom:
                case _Unmade():
                    path = await self._checkouts.make_tmp_workroom(
                        self._container_site.workspace_id, name_command_tmp(self._run.run_id)
                    )
                    self._workroom = _Made(path)
                    return path
                case _Made(path=path):
                    return path
                case _Closed():
                    return None
                case unexpected:
                    assert_never(unexpected)

    async def _read_ends(self, workroom: str, name: str) -> FileEnds | None:
        try:
            return await self._checkouts.read_file_ends(workroom, name, OUTPUT_END_BYTES)
        except TreeFailed:
            return None

    @property
    def _container_site(self) -> ContainerSite:
        site = self._images.site
        assert site is not None
        return site

    @property
    def _checkouts(self) -> Checkouts:
        return self._container_site.checkouts

    async def close(self) -> None:
        """Drop the run's /tmp workroom, if a command made it, however often this is cancelled,
        publishing a failure to drop it; no command runs after."""
        async with self._making:
            workroom, self._workroom = self._workroom, _Closed()
        if isinstance(workroom, _Made):
            await waited_out(self._drop(workroom.path))

    async def _drop(self, path: str) -> None:
        try:
            await self._checkouts.drop(path)
        except TreeFailed as exc:
            message = f"The workroom at {path} couldn't be dropped and is left over: {exc}"
            await self._site.publish(ErrorOccurred(code=GIT_FAILED, message=message))


async def _await[T](work: Awaitable[T]) -> T:
    return await work


async def _end(runner: RunStep, step: VerificationStep, root: str) -> CommandEnding:
    try:
        return end_command(await runner(step, root))
    except _TimedOut:
        return CommandTimedOut("")


@asynccontextmanager
async def enter_pod_commands(site: CommandSite, run: CommandsRun) -> AsyncIterator[PodCommands]:
    """The run's commands, closed however the block ends."""
    commands = PodCommands(site, run)
    try:
        yield commands
    finally:
        await commands.close()
