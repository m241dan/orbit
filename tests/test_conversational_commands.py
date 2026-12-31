import asyncio
from collections.abc import Mapping

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.ports import ContainerPlace, Reply, StepRunner
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.command_places import NO_POD_COMMANDS
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.roles import Role
from orbit.agent.domain.verification import StepOutcome, StepPassed, VerificationStep
from orbit.execution import ignore_awaited
from orbit.protocol import (
    EXPERIMENTER,
    PLANNER,
    CancelTurn,
    SendMessage,
    Settings,
    TurnEndReason,
)
from tests.agent_fakes import ROLES, Call, build_desk, send, until_idle
from tests.agent_fakes import WORKSPACE as AGENT_WORKSPACE
from tests.command_scenarios import LISTED, UNLISTED, RecordedSteps, Scenario, start
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR


def set_to_shell(role: Role) -> Role:
    tools = role.tools.model_copy(update={"workspace": "shell"})
    return role.model_copy(update={"workspace": "copy", "tools": tools})


SHELL_PLANNER = {**ROLES, PLANNER: set_to_shell(ROLES[PLANNER])}


class CommandingChat:
    """A conversational turn calling ``run_command`` once with ``arguments``, its reply kept in
    :attr:`replies`."""

    def __init__(self, arguments: Mapping[str, object] | None = None) -> None:
        self.arguments = arguments or {"command": "echo hi"}
        self.replies: list[Reply] = []

    async def play(self, call: Call) -> TurnEndReason:
        self.replies.append(await call("run_command", **self.arguments))
        return "completed"


async def converse(
    role: str,
    chat: CommandingChat,
    habitats: HabitatSettings = LISTED,
    roles: Mapping[str, Role] = ROLES,
    run_step: StepRunner | None = None,
) -> Scenario:
    steps = run_step or RecordedSteps()
    held = steps.checkouts if isinstance(steps, RecordedSteps) else FakeCheckouts()
    scenario = await start(
        (),
        steps,
        habitats,
        roles=roles,
        habitat_checkouts=HabitatCheckouts(held, LOCAL_MIRROR),
    )
    scenario.launcher.planner_turns = [chat.play]
    try:
        await send(scenario.host, SendMessage(agent=role, text="Try it."))
        await asyncio.wait_for(until_idle(scenario.host, None), 10)
    finally:
        await scenario.plane.close()
    return scenario


async def test_a_listed_shell_experimenters_run_command_returns_the_commands_output() -> None:
    chat = CommandingChat()

    scenario = await converse(EXPERIMENTER, chat)

    [launch] = scenario.launcher.launches
    assert launch.settings.workspace_level == "write"
    assert "run_command" in launch.tools
    [reply] = chat.replies
    assert not reply.is_error
    assert reply.text.startswith("Exit status 0.\n\nhi")


async def test_a_listed_experimenters_command_reaches_the_step_runner_as_exactly_sh_c() -> None:
    steps = RecordedSteps()

    await converse(EXPERIMENTER, CommandingChat(), run_step=steps)

    assert [step.command for step in steps.steps] == [("sh", "-c", "echo hi")]


async def test_a_listed_experimenters_reply_holds_what_the_step_runner_returned() -> None:
    chat = CommandingChat()
    ran: list[VerificationStep] = []

    async def run_step(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        ran.append(step)
        return StepPassed("hello from the pod\n")

    await converse(EXPERIMENTER, chat, run_step=run_step)

    assert [step.command for step in ran] == [("sh", "-c", "echo hi")]
    [reply] = chat.replies
    assert not reply.is_error
    assert reply.text.startswith("Exit status 0.\n\nhello from the pod")


async def test_a_listed_planner_set_to_shell_runs_commands_too() -> None:
    chat = CommandingChat()

    scenario = await converse(PLANNER, chat, roles=SHELL_PLANNER)

    [launch] = scenario.launcher.launches
    assert "run_command" in launch.tools
    [reply] = chat.replies
    assert reply.text.startswith("Exit status 0.\n\nhi")


async def test_an_unlisted_experimenter_keeps_its_shell_and_is_refused_run_command() -> None:
    chat = CommandingChat()

    scenario = await converse(EXPERIMENTER, chat, UNLISTED)

    [launch] = scenario.launcher.launches
    assert launch.settings.workspace_level == "shell"
    assert "run_command" not in launch.tools
    assert chat.replies == [Reply("Your role (experimenter) can't use run_command.", is_error=True)]


async def test_a_listed_experimenters_run_command_without_a_command_is_refused() -> None:
    chat = CommandingChat({"command": ""})

    await converse(EXPERIMENTER, chat)

    assert chat.replies == [Reply("command must be a shell command line.", is_error=True)]


async def test_a_conversations_commands_are_closed_when_its_turn_ends() -> None:
    checkouts = FakeCheckouts()

    await converse(EXPERIMENTER, CommandingChat(), run_step=RecordedSteps(checkouts=checkouts))

    [workroom] = checkouts.tmp_workrooms
    assert workroom in checkouts.dropped


class HangingChat:
    """A conversational turn whose ``run_command`` call is held, its reply kept in
    :attr:`replies`, while the step runner holds the command; :attr:`began` is set as it starts."""

    def __init__(self) -> None:
        self.began = asyncio.Event()
        self.stopped = asyncio.Event()
        self.replies: list[asyncio.Future[Reply]] = []

    async def play(self, call: Call) -> TurnEndReason:
        self.replies.append(asyncio.ensure_future(call("run_command", command="sleep 600")))
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    async def run_step(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.began.set()
        try:
            await asyncio.Event().wait()
        finally:
            self.stopped.set()
        raise AssertionError("unreachable")


async def start_hanging(hanging: HangingChat, checkouts: FakeCheckouts) -> Scenario:
    scenario = await start(
        (), hanging.run_step, LISTED, habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR)
    )
    scenario.launcher.planner_turns = [hanging.play]
    await send(scenario.host, SendMessage(agent=EXPERIMENTER, text="Try it."))
    await asyncio.wait_for(hanging.began.wait(), 10)
    return scenario


async def test_a_command_held_when_the_conversations_turn_is_cancelled_is_answered() -> None:
    hanging = HangingChat()
    checkouts = FakeCheckouts()
    scenario = await start_hanging(hanging, checkouts)
    try:
        await send(scenario.host, CancelTurn(lane=EXPERIMENTER))
        reply = await asyncio.wait_for(hanging.replies[0], 10)
        await asyncio.wait_for(until_idle(scenario.host, None), 10)
    finally:
        await scenario.plane.close()

    assert reply == Reply("The run ended before the command finished.", is_error=True)
    [workroom] = checkouts.tmp_workrooms
    assert workroom in checkouts.dropped


async def test_a_run_command_call_cancelled_by_its_caller_stops_its_command() -> None:
    hanging = HangingChat()
    scenario = await start_hanging(hanging, FakeCheckouts())
    try:
        hanging.replies[0].cancel()
        await asyncio.wait_for(hanging.stopped.wait(), 10)
    finally:
        await scenario.plane.close()

    assert hanging.replies[0].cancelled()


async def test_a_bare_desks_listed_experimenter_turn_without_a_line_watch_says_it_cant_run() -> (
    None
):
    chat = CommandingChat({"command": "ls"})
    desk, launcher = build_desk(ignore_awaited)
    desk.pod_commands = (AGENT_WORKSPACE,)
    launcher.planner_turns = [chat.play]
    planner = PlannerChat(desk, Tasks(TaskBoard(), ignore_awaited), lambda: (), EXPERIMENTER)

    async for _ in planner.run_turn("turn", "Try it.", Settings()):
        pass
    await planner.close()
    await desk.stop()

    assert launcher.launches[-1].settings.workspace_level == "write"
    assert chat.replies == [Reply(NO_POD_COMMANDS, is_error=True)]
