import asyncio
from dataclasses import replace

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import AgentLaunch, ContainerPlace, Reply
from orbit.agent.domain.memory import NO_MEMORY, MemoryWait, convert_megabytes
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.protocol import (
    COMMAND_WORK,
    Activity,
    AddTask,
    CancelTurn,
    RunTasks,
    Settings,
    TaskSpec,
    TurnEndReason,
)
from orbit.tracing import AttributeKey, SpanName
from tests.agent_fakes import Call, send
from tests.background_fakes import RecordedSpan, RecordingTelemetry
from tests.command_scenarios import (
    LISTED,
    SHELL_TASK,
    UNLISTED,
    CommandingCoder,
    RecordedSteps,
    Scenario,
    run_scenario,
    start,
)
from tests.connection_helpers import joined
from tests.habitat_path import LOCAL_MIRROR
from tests.local_runtime import LOCAL_CAPACITY, LocalRuntime
from tests.memory_fakes import as_pod
from tests.plane_fakes import told_activity
from tests.waiting import eventually


def turn_memories(runtime: LocalRuntime) -> list[int | None]:
    return [
        None if spec.memory is None else spec.memory.megabytes
        for _, spec in runtime.started
        if spec.kind == "turn"
    ]


async def test_a_listed_coder_is_launched_at_write_with_run_command_and_agent_memory() -> None:
    scenario = await run_scenario(CommandingCoder(), RecordedSteps())

    [launch] = scenario.launcher.launches
    assert launch.agent.role == "coder"
    assert launch.settings.workspace_level == "write"
    assert "run_command" in launch.tools
    assert turn_memories(scenario.runtime) == [1500]


async def test_an_unlisted_coder_is_launched_at_shell_without_run_command_with_memory_mb() -> None:
    scenario = await run_scenario(CommandingCoder(), RecordedSteps(), UNLISTED)

    [launch] = scenario.launcher.launches
    assert launch.settings.workspace_level == "shell"
    assert "run_command" not in launch.tools
    assert turn_memories(scenario.runtime) == [3000]


async def test_an_unlisted_coders_launch_is_the_launch_of_a_workspace_no_setting_names() -> None:
    unlisted = await run_scenario(CommandingCoder(), RecordedSteps(), UNLISTED)
    elsewhere = await run_scenario(
        CommandingCoder(),
        RecordedSteps(),
        UNLISTED.model_copy(update={"pod_commands": ("w-other",)}),
    )

    assert comparable(elsewhere.launcher.launches) == comparable(unlisted.launcher.launches)


def comparable(launches: list[AgentLaunch]) -> list[AgentLaunch]:
    return [replace(launch, process_tag="") for launch in launches]


async def test_an_unlisted_coder_calling_run_command_gets_the_refusal_of_a_tool_it_lacks() -> None:
    coder = CommandingCoder()
    steps = RecordedSteps()

    await run_scenario(coder, steps, UNLISTED)

    assert coder.replies == [Reply("Your role (coder) can't use run_command.", is_error=True)]
    assert [step.command[0] for step in steps.steps] == ["smoke"]


async def test_a_read_level_task_of_a_listed_coder_keeps_its_level_and_lacks_run_command() -> None:
    scenario = await run_scenario(
        CommandingCoder(),
        RecordedSteps(),
        task=TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="read")),
    )

    [launch] = scenario.launcher.launches
    assert launch.settings.workspace_level == "read"
    assert "run_command" not in launch.tools


async def test_a_listed_coders_command_runs_as_sh_c_through_the_step_runner() -> None:
    coder = CommandingCoder()
    steps = RecordedSteps()

    await run_scenario(coder, steps)

    assert steps.steps[0].command == ("sh", "-c", "echo hi")
    [reply] = coder.replies
    assert not reply.is_error
    assert reply.text.startswith("Exit status 0.\n\nhi")
    assert "/tmp/orbit-output-1.txt" in reply.text


async def test_a_failing_command_is_an_error_reply_with_its_status_and_output() -> None:
    coder = CommandingCoder()
    steps = RecordedSteps(StepFailed("boom\n", exit_status=1))

    await run_scenario(coder, steps)

    [reply] = coder.replies
    assert reply.is_error
    assert reply.text.startswith("Exit status 1.\n\nboom")


async def test_a_missing_program_names_needs_habitat_to_a_coder_granted_it() -> None:
    coder = CommandingCoder({"command": "protoc --version"})
    steps = RecordedSteps(StepFailed("sh: 1: protoc: not found\n", exit_status=127))

    await run_scenario(coder, steps)

    [reply] = coder.replies
    assert "The program protoc isn't in the habitat" in reply.text
    assert "needs_habitat" in reply.text


async def test_a_timeout_over_twenty_five_minutes_is_refused_without_running() -> None:
    coder = CommandingCoder({"command": "make", "timeout_minutes": 26})
    steps = RecordedSteps()

    await run_scenario(coder, steps)

    assert coder.replies == [
        Reply("timeout_minutes must be a whole number from 1 to 25.", is_error=True)
    ]
    assert [step.command[0] for step in steps.steps] == ["smoke"]


class HangingCommand:
    """A coder whose ``run_command`` call is left held, its reply kept in :attr:`replies`, while
    the step runner holds the command until it's stopped; :attr:`began` is set as it starts."""

    def __init__(self) -> None:
        self.began = asyncio.Event()
        self.replies: list[asyncio.Future[Reply]] = []

    async def play(self, call: Call) -> TurnEndReason:
        await call("get_task")
        self.replies.append(asyncio.ensure_future(call("run_command", command="sleep 600")))
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    async def run_step(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.began.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


async def start_hanging(hanging: HangingCommand) -> Scenario:
    scenario = await start(hanging.play, hanging.run_step, LISTED)
    await send(scenario.host, AddTask(task=SHELL_TASK))
    await send(scenario.host, RunTasks())
    await asyncio.wait_for(hanging.began.wait(), 10)
    return scenario


async def test_a_command_held_when_the_task_is_cancelled_is_answered() -> None:
    hanging = HangingCommand()
    scenario = await start_hanging(hanging)
    try:
        await send(scenario.host, CancelTurn())
        reply = await asyncio.wait_for(hanging.replies[0], 10)
    finally:
        await scenario.plane.close()

    assert reply == Reply("The run ended before the command finished.", is_error=True)


async def test_a_command_held_when_orbit_shuts_down_is_answered() -> None:
    hanging = HangingCommand()
    scenario = await start_hanging(hanging)

    await asyncio.wait_for(scenario.plane.close(), 10)

    reply = await asyncio.wait_for(hanging.replies[0], 10)
    assert reply.is_error


async def test_a_command_is_recorded_in_a_span_under_its_request_without_its_line() -> None:
    telemetry = RecordingTelemetry()

    await run_scenario(CommandingCoder(), RecordedSteps(), telemetry=telemetry)

    [span] = telemetry.named(SpanName.POD_COMMAND)
    assert isinstance(span.parent, RecordedSpan)
    assert span.parent.name == SpanName.AGENT_REQUEST
    assert span.attributes[AttributeKey.POD_COMMAND_ENDING] == "exited"
    assert span.attributes[AttributeKey.POD_COMMAND_EXIT_STATUS] == 0
    assert all("echo" not in str(value) for value in span.attributes.values())


POD_MEMORY_MB = 2500
AGENT_MEMORY_MB = 1500
FILLED = LISTED.model_copy(update={"memory_mb": POD_MEMORY_MB, "agent_memory_mb": AGENT_MEMORY_MB})


async def test_a_command_waiting_for_memory_is_told_in_its_sessions_activity_until_it_runs() -> (
    None
):
    coder = CommandingCoder()
    steps = RecordedSteps()
    checkouts = HabitatCheckouts(steps.checkouts, LOCAL_MIRROR)
    scenario = await start(coder.play, steps, FILLED, habitat_checkouts=checkouts)
    host = scenario.host
    outside = LOCAL_CAPACITY - convert_megabytes(AGENT_MEMORY_MB)
    full = host.container_memory.hold("other", "other-1", "t9", outside, as_pod("ahead"))
    await full.__aenter__()
    connection = await joined(scenario.plane, host=host)
    try:
        await send(host, AddTask(task=SHELL_TASK))
        await send(host, RunTasks())
        await eventually(lambda: host.activity.waiting_for_memory != ())

        [launch] = scenario.launcher.launches
        task_id = launch.agent.task_id
        pod = convert_megabytes(POD_MEMORY_MB)
        assert host.activity.waiting_for_memory == (
            MemoryWait(task_id, NO_MEMORY, pod, COMMAND_WORK),
        )
        wait = Activity(
            kind="waiting_for_memory",
            task_id=task_id,
            free_bytes=0,
            needed_bytes=pod.bytes,
            work="command",
        )
        assert wait in told_activity(connection)
        assert coder.replies == []
        await full.__aexit__(None, None, None)
        await eventually(lambda: coder.replies != [], timeout=10)
        assert not host.activity.waiting_for_memory
        assert all(each.kind != "waiting_for_memory" for each in told_activity(connection))
    finally:
        await scenario.plane.close()

    [reply] = coder.replies
    assert reply.text.startswith("Exit status 0.")
