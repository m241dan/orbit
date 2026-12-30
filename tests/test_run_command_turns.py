import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

import pytest

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.ports import ContainerPlace, KilledForMemory, Reply
from orbit.agent.domain.command_endings import COMMAND_HOLDING
from orbit.agent.domain.command_places import (
    COMMAND_RESTARTED,
    RUN_COMMAND_ANSWER_LIMIT,
    word_command_unanswered,
)
from orbit.agent.domain.habitat_settings import find_memory_gate
from orbit.agent.domain.memory import Memory, MemoryHolding, convert_megabytes
from orbit.agent.domain.tools import NEEDS_HABITAT
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.agent.external.claude_cli import tool_rules
from orbit.agent.external.kiro_agents import (
    BUILTIN_SELECTOR,
    build_kiro_acp_agent_config,
    kiro_tool_name,
)
from orbit.protocol import CODER, AddTask, RunTasks, TurnEndReason
from tests.agent_fakes import ROLES, Call, desk_of, run, send, with_orbit_tools
from tests.command_scenarios import (
    LISTED,
    SHELL_TASK,
    SMOKE,
    UNLISTED,
    CommandingCoder,
    RecordedSteps,
    Scenario,
    run_scenario,
    start,
)
from tests.loop_quiet import quiet_within
from tests.waiting import eventually


class GatedSteps:
    """A step runner logging each step's start and end by its program, ``sh`` for a command,
    waiting first for the gate :attr:`gates` holds for that program, if any, and answering with
    :attr:`outcomes`' outcome for it, or a pass; :attr:`began` is set per program as it
    starts."""

    def __init__(self) -> None:
        self.log: list[str] = []
        self.gates: dict[str, asyncio.Event] = {}
        self.outcomes: dict[str, StepOutcome] = {}
        self.began: defaultdict[str, asyncio.Event] = defaultdict(asyncio.Event)

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        program = step.command[0]
        self.log.append(f"start {program}")
        self.began[program].set()
        gate = self.gates.get(program)
        if gate is not None:
            await gate.wait()
        self.log.append(f"end {program}")
        return self.outcomes.get(program, StepPassed("ok"))


class GatedSleep:
    """A sleep noting each length it's asked for in :attr:`asked`, and ending once the gate
    :attr:`gates` holds for that length opens; a length without one never ends."""

    def __init__(self, *opened: timedelta) -> None:
        self.asked: list[timedelta] = []
        self.gates: defaultdict[timedelta, asyncio.Event] = defaultdict(asyncio.Event)
        for length in opened:
            self.gates[length].set()

    async def __call__(self, duration: timedelta) -> None:
        self.asked.append(duration)
        await self.gates[duration].wait()


class HeldCalls:
    """A coder making each call it's told to through :attr:`calls` and keeping its reply's
    future in :attr:`replies`, until :attr:`done` is set, when it completes its task."""

    def __init__(self) -> None:
        self.calls: asyncio.Queue[tuple[str, dict[str, object]]] = asyncio.Queue()
        self.replies: list[asyncio.Future[Reply]] = []
        self.done = asyncio.Event()
        self.ready = asyncio.Event()

    async def play(self, call: Call) -> TurnEndReason:
        await call("get_task")
        self.ready.set()
        while not self.done.is_set():
            tool, arguments = await self.calls.get()
            self.replies.append(asyncio.ensure_future(call(tool, **arguments)))
        await call("complete_task", summary="Add a flag")
        return "completed"

    async def ask(self, tool: str, **arguments: object) -> asyncio.Future[Reply]:
        count = len(self.replies)
        await self.calls.put((tool, arguments))
        await eventually(lambda: len(self.replies) > count, poll=0)
        return self.replies[-1]


async def start_held(
    coder: HeldCalls, steps: GatedSteps, sleep: GatedSleep | None = None
) -> Scenario:
    options = {} if sleep is None else {"sleep": sleep}
    scenario = await start(coder.play, steps, LISTED, **options)
    await send(scenario.host, AddTask(task=SHELL_TASK))
    await send(scenario.host, RunTasks())
    await asyncio.wait_for(coder.ready.wait(), 10)
    return scenario


async def test_a_command_called_during_a_check_waits_for_it_to_end() -> None:
    coder, steps = HeldCalls(), GatedSteps()
    steps.gates["smoke"] = asyncio.Event()
    scenario = await start_held(coder, steps)
    try:
        check = await coder.ask("run_check", step=SMOKE.name)
        await asyncio.wait_for(steps.began["smoke"].wait(), 10)
        command = await coder.ask("run_command", command="echo hi")
        await quiet_within(1)
        assert steps.log == ["start smoke"]

        steps.gates["smoke"].set()
        await asyncio.wait_for(asyncio.gather(check, command), 10)
    finally:
        await scenario.plane.close()

    assert steps.log[:4] == ["start smoke", "end smoke", "start sh", "end sh"]
    assert not command.result().is_error


async def test_a_command_whose_call_is_cancelled_is_stopped() -> None:
    coder, steps = HeldCalls(), GatedSteps()
    steps.gates["sh"] = asyncio.Event()
    scenario = await start_held(coder, steps)
    try:
        command = await coder.ask("run_command", command="make")
        await asyncio.wait_for(steps.began["sh"].wait(), 10)
        command.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(command, 10)
        await eventually(lambda: not find_running_pods(scenario))
    finally:
        await scenario.plane.close()

    assert "end sh" not in steps.log


def find_running_pods(scenario: Scenario) -> list[str]:
    runtime = scenario.runtime
    return [
        container_id
        for container_id, spec in runtime.started
        if spec.kind != "turn" and container_id in runtime.containers
    ]


async def test_a_command_still_running_after_the_answer_limit_is_stopped_and_says_so() -> None:
    coder, steps, sleep = HeldCalls(), GatedSteps(), GatedSleep()
    steps.gates["sh"] = asyncio.Event()
    scenario = await start_held(coder, steps, sleep)
    try:
        command = await coder.ask("run_command", command="make")
        await asyncio.wait_for(steps.began["sh"].wait(), 10)
        sleep.gates[RUN_COMMAND_ANSWER_LIMIT].set()
        reply = await asyncio.wait_for(command, 10)
    finally:
        await scenario.plane.close()

    assert reply == Reply(word_command_unanswered("started").text, is_error=True)
    assert "end sh" not in steps.log


async def test_a_command_unstarted_by_the_answer_limit_says_it_hadnt_started() -> None:
    coder, steps, sleep = HeldCalls(), GatedSteps(), GatedSleep()
    steps.gates["smoke"] = asyncio.Event()
    scenario = await start_held(coder, steps, sleep)
    try:
        await coder.ask("run_check", step=SMOKE.name)
        await asyncio.wait_for(steps.began["smoke"].wait(), 10)
        command = await coder.ask("run_command", command="make")
        await eventually(lambda: RUN_COMMAND_ANSWER_LIMIT in sleep.asked, poll=0)
        sleep.gates[RUN_COMMAND_ANSWER_LIMIT].set()
        reply = await asyncio.wait_for(command, 10)
    finally:
        await scenario.plane.close()

    assert reply == Reply(word_command_unanswered("unstarted").text, is_error=True)
    assert "start sh" not in steps.log


async def test_a_command_past_its_timeout_is_stopped_and_its_reply_says_so() -> None:
    coder, steps = HeldCalls(), GatedSteps()
    steps.gates["sh"] = asyncio.Event()
    sleep = GatedSleep(timedelta(minutes=1))
    scenario = await start_held(coder, steps, sleep)
    try:
        command = await coder.ask("run_command", command="make", timeout_minutes=1)
        reply = await asyncio.wait_for(command, 10)
    finally:
        await scenario.plane.close()

    assert reply.is_error
    assert reply.text.startswith("The command didn't finish within 1 minute and was stopped.")
    assert timedelta(minutes=1) in sleep.asked


async def test_a_command_killed_for_memory_says_so_and_names_memory_mb() -> None:
    coder = CommandingCoder()
    steps = RecordedSteps(StepKilled("building\n"))

    await run_scenario(coder, steps)

    [reply] = coder.replies
    assert reply.is_error
    assert reply.text.startswith("The command ran out of memory and was killed. Raise memory_mb")


async def test_a_missing_program_names_no_needs_habitat_to_a_role_without_it() -> None:
    coder = CommandingCoder({"command": "protoc --version"})
    steps = RecordedSteps(StepFailed("sh: 1: protoc: not found\n", exit_status=127))
    lacking = tuple(tool for tool in ROLES[CODER].tools.orbit if tool != NEEDS_HABITAT)
    roles = {**ROLES, CODER: with_orbit_tools(ROLES[CODER], lacking)}

    await run_scenario(coder, steps, roles=roles)

    [reply] = coder.replies
    assert reply.text.startswith("Exit status 127.")
    assert "needs_habitat" not in reply.text


async def test_a_command_held_as_its_agent_is_killed_for_memory_says_it_was_restarted() -> None:
    steps = GatedSteps()
    steps.gates["sh"] = asyncio.Event()
    held: list[asyncio.Future[Reply]] = []

    async def killed_during_a_command(call: Call) -> TurnEndReason:
        await call("get_task")
        held.append(asyncio.ensure_future(call("run_command", command="make")))
        await asyncio.wait_for(steps.began["sh"].wait(), 5)
        raise KilledForMemory("claude was killed for memory")

    async def claims_done(call: Call) -> TurnEndReason:
        await call("complete_task", summary="Add a flag")
        return "completed"

    scenario = await start((killed_during_a_command, claims_done), steps, LISTED)
    try:
        await asyncio.wait_for(run(scenario.host, SHELL_TASK), 10)
    finally:
        await scenario.plane.close()

    assert await asyncio.wait_for(held[0], 5) == Reply(COMMAND_RESTARTED, is_error=True)


class RecordedMemory(ContainerMemory):
    """Memory that lets everything start at once, noting each hold's limit and holding."""

    def __init__(self) -> None:
        super().__init__(find_memory_gate(LISTED))
        self.holds: list[tuple[Memory | None, MemoryHolding]] = []

    @asynccontextmanager
    async def hold(
        self,
        group: str,
        member: str,
        asker: str | None,
        limit: Memory | None,
        holding: MemoryHolding,
    ) -> AsyncIterator[None]:
        self.holds.append((limit, holding))
        yield


async def test_a_listed_coders_turn_holds_agent_memory_as_an_agent_lending_nothing() -> None:
    coder, steps, memory = CommandingCoder(), RecordedSteps(), RecordedMemory()
    scenario = await start(coder.play, steps, LISTED)
    desk = desk_of(scenario.host)
    assert desk is not None
    desk.container_memory = lambda: memory
    try:
        await asyncio.wait_for(run(scenario.host, SHELL_TASK), 10)
    finally:
        await scenario.plane.close()

    turn, command = memory.holds
    assert turn[0] == convert_megabytes(1500)
    assert (turn[1].kind, turn[1].lending) == ("agent", "lends_nothing")
    assert command == (convert_megabytes(3000), COMMAND_HOLDING)


async def test_a_listed_coders_turn_starts_from_the_bootstrap_slice_unlike_an_unlisted() -> None:
    listed = await run_scenario(CommandingCoder(), RecordedSteps())
    unlisted = await run_scenario(CommandingCoder(), RecordedSteps(), UNLISTED)

    assert listed.runtime.slices == [LISTED.bootstrap_image]
    assert unlisted.runtime.slices == []


async def test_a_listed_coders_launch_denies_claudes_shell_and_gives_kiro_none() -> None:
    scenario = await run_scenario(CommandingCoder(), RecordedSteps())

    [launch] = scenario.launcher.launches
    claude = tool_rules(launch.settings, launch.tools)
    assert {"Bash", "PowerShell", "Monitor"} <= set(claude.denied)
    assert "mcp__orbit__run_command" in claude.allowed
    kiro = build_kiro_acp_agent_config("Rules.", launch)
    assert kiro_tool_name("run_command") in kiro["tools"]
    assert BUILTIN_SELECTOR not in kiro["tools"]
