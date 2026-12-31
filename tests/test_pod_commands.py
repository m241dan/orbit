import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta

import pytest

from orbit.agent.application.agent_trace import trace_command
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.keeper import Clock
from orbit.agent.application.pod_commands import (
    CommandSite,
    CommandsRun,
    PodCommands,
    enter_pod_commands,
    hold_command_memory,
)
from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.command_endings import (
    COMMAND_HOLDING,
    COMMANDS_CLOSED,
    MAX_COMMAND_OUTPUT_BYTES,
    CommandExited,
    CommandKilledForMemory,
    CommandRun,
    CommandTimedOut,
    CommandTimes,
    CommandUnstarted,
    OutputFile,
)
from orbit.agent.domain.containers import BindMount, MountMode, RunNetwork
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY_SIZES
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.memory import (
    Memory,
    MemoryGate,
    MemoryHolding,
    MemorySizes,
    convert_megabytes,
)
from orbit.agent.domain.mounts import AGENT_HOME, CONTRACT_TARGET, UPLOADS_TARGET
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepPassed,
    classify_step_exit,
)
from orbit.protocol import COMMAND_WORK, GIT_FAILED, ErrorOccurred, Event
from orbit.tracing import AttributeKey, SpanName
from tests.background_fakes import RecordedSpan, RecordingTelemetry
from tests.habitat_fakes import FakeCheckouts
from tests.pod_command_fakes import (
    GatedSleep,
    LoggedRuntime,
    NotedHold,
    RecordedSteps,
    SteppedClock,
    TickingClock,
)
from tests.waiting import eventually

MIRROR = "/state/mirrors/w1.git"
CHECKOUT = "/state/checkouts/w1/coder"
CONTRACT = "/state/contracts/w1/pair-1"
SPEC_COPY = "/state/checkouts/w1/spec-copy-1"
UPLOADS = "/state/uploads/w1"
TMP = "/state/checkouts/w1/command-tmp-agent-1"
PROXY = {"HTTPS_PROXY": "http://10.213.1.1:3128"}
TEN_MINUTES = timedelta(minutes=10)
PROVEN = replace(
    start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ()),
    state="proven",
    slice_digest="sha256:a",
)


def place_of(mode: MountMode) -> RunPlace:
    return RunPlace(
        CHECKOUT,
        CHECKOUT,
        (
            BindMount(CHECKOUT, CHECKOUT, mode),
            BindMount(MIRROR, MIRROR, "read-only"),
            BindMount(UPLOADS, UPLOADS_TARGET, "read-only"),
            BindMount(CONTRACT, CONTRACT_TARGET, "read-only"),
            BindMount(SPEC_COPY, f"{CHECKOUT}/spec", "read-only"),
        ),
    )


async def find_proxy() -> dict[str, str]:
    return PROXY


@dataclass
class Rig:
    log: list[str] = field(default_factory=list)
    checkouts: FakeCheckouts = field(default_factory=FakeCheckouts)
    published: list[Event] = field(default_factory=list)
    record: HabitatRecord | None = PROVEN
    start_failure: str | None = None
    clock: Clock = field(default_factory=TickingClock)
    sleep: GatedSleep = field(default_factory=GatedSleep)
    memory: MemorySizes = DEFAULT_MEMORY_SIZES

    def __post_init__(self) -> None:
        self.runtime = LoggedRuntime(self.log, self.start_failure)
        self.steps = RecordedSteps(self.log, self.checkouts)
        self.hold = NotedHold(self.log)
        record = self.record
        self.images = StepImages(
            ContainerSite(
                RunSite(self.runtime, memory=self.memory, addresses=RunAddresses()),
                "w1",
                MIRROR,
                lambda: record,
                self.checkouts,
                find_env=find_proxy,
                test_access="test-podman",
                tmp_size=convert_megabytes(100),
            )
        )

    async def publish(self, event: Event) -> None:
        self.published.append(event)

    @property
    def site(self) -> CommandSite:
        return CommandSite(self.images, self.steps, self.publish, self.clock, self.sleep)

    def run_of(self, run_id: str = "agent-1", mode: MountMode = "writable") -> CommandsRun:
        place = place_of(mode)
        return CommandsRun(run_id, place, self.images.choose_check_image(place.binds), self.hold)

    def commands(self, run_id: str = "agent-1", mode: MountMode = "writable") -> PodCommands:
        return PodCommands(self.site, self.run_of(run_id, mode))


async def test_a_command_runs_its_line_into_its_output_file_through_the_step_runner() -> None:
    rig = Rig()

    await rig.commands().run("make test && echo done", TEN_MINUTES)

    [ran] = rig.steps.runs
    assert ran.step.command == ("sh", "-c", "make test && echo done")
    assert ran.root == CHECKOUT
    assert ran.place == ContainerPlace(
        "container-1", CHECKOUT, output_file="/tmp/orbit-output-1.txt"
    )


async def test_a_worktree_commands_container_gets_what_a_checks_does_and_its_tmp() -> None:
    rig = Rig()

    await rig.commands().run("ls", TEN_MINUTES)

    [(_, spec)] = rig.runtime.started
    assert spec.binds == (
        BindMount(CHECKOUT, CHECKOUT, "writable"),
        BindMount(MIRROR, MIRROR, "read-only"),
        BindMount(CONTRACT, CONTRACT_TARGET, "read-only"),
        BindMount(SPEC_COPY, f"{CHECKOUT}/spec", "read-only"),
        BindMount(TMP, "/tmp", "writable"),
    )
    assert spec.network == RunNetwork("w1")
    assert spec.env == {**PROXY, "XDG_CACHE_HOME": "/tmp/.cache"}
    assert spec.memory == convert_megabytes(4096)
    assert spec.image == "sha256:a"
    assert rig.checkouts.tmp_workrooms == [TMP]


async def test_a_commands_container_has_no_login_home_test_podman_or_in_memory_tmp() -> None:
    rig = Rig()

    await rig.commands().run("ls", TEN_MINUTES)

    [(_, spec)] = rig.runtime.started
    assert not [bind for bind in spec.binds if bind.target.startswith(AGENT_HOME)]
    assert spec.home_files == {}
    assert spec.test_access == "none"
    assert spec.tmp_size is None
    assert spec.identity == "mapped"


async def test_a_snapshots_command_gets_its_checkout_read_only() -> None:
    rig = Rig()

    await rig.commands(mode="read-only").run("ls", TEN_MINUTES)

    [(_, spec)] = rig.runtime.started
    assert spec.binds[0] == BindMount(CHECKOUT, CHECKOUT, "read-only")


async def test_two_commands_of_a_run_share_its_tmp_workroom_made_once() -> None:
    rig = Rig()
    commands = rig.commands()

    await commands.run("touch /tmp/a", TEN_MINUTES)
    await commands.run("cat /tmp/a", TEN_MINUTES)

    tmps = [
        bind.source
        for _, spec in rig.runtime.started
        for bind in spec.binds
        if bind.target == "/tmp"
    ]
    assert tmps == [TMP, TMP]
    assert rig.checkouts.tmp_workrooms == [TMP]


async def test_two_commands_at_once_make_the_runs_tmp_workroom_once() -> None:
    rig = Rig()
    commands = rig.commands()

    await asyncio.gather(commands.run("a", TEN_MINUTES), commands.run("b", TEN_MINUTES))

    assert rig.checkouts.tmp_workrooms == [TMP]


async def test_two_runs_commands_get_tmp_workrooms_of_their_own() -> None:
    rig = Rig()

    await rig.commands("agent-1").run("ls", TEN_MINUTES)
    await rig.commands("agent-2").run("ls", TEN_MINUTES)

    assert rig.checkouts.tmp_workrooms == [TMP, "/state/checkouts/w1/command-tmp-agent-2"]


async def test_closing_the_commands_drops_their_tmp_workroom() -> None:
    rig = Rig()
    commands = rig.commands()
    await commands.run("ls", TEN_MINUTES)

    await commands.close()

    assert rig.checkouts.dropped == [TMP]


async def test_closing_commands_that_never_ran_drops_nothing() -> None:
    rig = Rig()

    await rig.commands().close()

    assert rig.checkouts.dropped == []


async def test_a_run_ending_in_failure_drops_its_tmp_workroom() -> None:
    rig = Rig()

    with pytest.raises(RuntimeError):
        async with enter_pod_commands(rig.site, rig.run_of()) as commands:
            await commands.run("ls", TEN_MINUTES)
            raise RuntimeError("the run failed")

    assert rig.checkouts.dropped == [TMP]


async def test_a_run_ending_well_drops_its_tmp_workroom() -> None:
    rig = Rig()

    async with enter_pod_commands(rig.site, rig.run_of()) as commands:
        await commands.run("ls", TEN_MINUTES)

    assert rig.checkouts.dropped == [TMP]


async def test_a_run_cancelled_mid_command_drops_its_tmp_workroom_after_the_container() -> None:
    rig = Rig()
    rig.steps.gate = asyncio.Event()

    async def run() -> None:
        async with enter_pod_commands(rig.site, rig.run_of()) as commands:
            await commands.run("sleep 600", TEN_MINUTES)

    running = asyncio.create_task(run())
    await eventually(lambda: rig.steps.runs)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert rig.checkouts.dropped == [TMP]
    assert rig.runtime.stopped == ["container-1"]
    assert rig.log[-2:] == ["stop container-1", "released"]


async def test_a_tmp_workroom_that_cant_be_dropped_is_published_as_left_over() -> None:
    rig = Rig(checkouts=FakeCheckouts(drop_failure="busy"))
    commands = rig.commands()
    await commands.run("ls", TEN_MINUTES)

    await commands.close()

    assert rig.published == [
        ErrorOccurred(
            code=GIT_FAILED,
            message=f"The workroom at {TMP} couldn't be dropped and is left over: busy",
        )
    ]


async def test_a_command_after_the_run_closed_is_unstarted_and_makes_no_workroom() -> None:
    rig = Rig()
    commands = rig.commands()
    await commands.close()

    run = await commands.run("ls", TEN_MINUTES)

    assert run.ending == CommandUnstarted(COMMANDS_CLOSED)
    assert rig.checkouts.tmp_workrooms == []
    assert rig.runtime.started == []


async def test_a_command_holds_the_pod_size_only_while_its_container_lives() -> None:
    rig = Rig()

    await rig.commands().run("ls", TEN_MINUTES)

    assert rig.log == [
        "waiting for 4096",
        "held",
        "start container-1",
        "run ls",
        "stop container-1",
        "released",
    ]


async def test_a_command_holds_and_gives_its_container_the_sites_pod_size() -> None:
    rig = Rig(memory=replace(DEFAULT_MEMORY_SIZES, pod=convert_megabytes(1536)))

    await rig.commands().run("ls", TEN_MINUTES)

    [(_, spec)] = rig.runtime.started
    assert rig.log[0] == "waiting for 1536"
    assert spec.memory == convert_megabytes(1536)


async def test_a_commands_timeout_doesnt_count_while_it_waits_for_memory() -> None:
    rig = Rig()
    rig.hold.gate = asyncio.Event()
    running = asyncio.create_task(rig.commands().run("ls", TEN_MINUTES))
    await eventually(lambda: rig.log == ["waiting for 4096"])

    assert rig.sleep.asked == []

    rig.hold.gate.set()
    run = await running
    assert run.ending == CommandExited(0, "ok")
    assert rig.sleep.asked == [TEN_MINUTES]


async def test_a_command_past_its_timeout_is_stopped_and_its_container_removed() -> None:
    rig = Rig()
    rig.steps.gate = asyncio.Event()
    rig.sleep.gate.set()

    rig.steps.printed_first = b"so far\n"

    run = await rig.commands().run("sleep 600", timedelta(minutes=2))

    assert run.ending == CommandTimedOut("so far\n")
    assert run.output_file == OutputFile("/tmp/orbit-output-1.txt", 7)
    assert rig.sleep.asked == [timedelta(minutes=2)]
    assert rig.runtime.stopped == ["container-1"]
    assert rig.log[-2:] == ["stop container-1", "released"]


async def test_a_command_exiting_non_zero_ends_with_its_status_and_output() -> None:
    rig = Rig()
    rig.steps.outcome = StepFailed("broke\n", exit_status=1)

    run = await rig.commands().run("make", TEN_MINUTES)

    assert run.ending == CommandExited(1, "broke\n")


async def test_a_command_killed_for_memory_ends_so() -> None:
    rig = Rig()
    rig.steps.outcome = StepKilled("half\n")

    run = await rig.commands().run("make", TEN_MINUTES)

    assert run.ending == CommandKilledForMemory("half\n")


async def test_a_command_without_a_proven_image_is_unstarted_holding_nothing() -> None:
    rig = Rig(record=None)

    run = await rig.commands().run("ls", TEN_MINUTES)

    assert isinstance(run.ending, CommandUnstarted)
    assert rig.log == []
    assert rig.checkouts.tmp_workrooms == []


async def test_a_command_whose_container_cant_start_is_unstarted_with_the_runtimes_reason() -> None:
    rig = Rig(start_failure="no space")

    run = await rig.commands().run("ls", TEN_MINUTES)

    assert run.ending == CommandUnstarted("no space")
    assert run.output_file is None
    assert rig.log == ["waiting for 4096", "held", "released"]


async def test_a_command_whose_shell_cant_start_is_unstarted_with_no_output_file() -> None:
    rig = Rig()
    rig.steps.outcome = StepFailed("exec: sh: not found")

    run = await rig.commands().run("ls", TEN_MINUTES)

    assert run.ending == CommandUnstarted("exec: sh: not found")
    assert run.output_file is None


async def test_a_command_whose_tmp_workroom_cant_be_made_is_unstarted() -> None:
    rig = Rig(checkouts=FakeCheckouts(make_failure="disk full"))

    run = await rig.commands().run("ls", TEN_MINUTES)

    assert run.ending == CommandUnstarted("disk full")
    assert rig.log == []


async def test_a_commands_whole_output_is_left_in_a_file_of_its_own_in_tmp() -> None:
    rig = Rig()
    rig.steps.outcome = StepFailed("broke\n", exit_status=2)
    commands = rig.commands()

    first = await commands.run("make", TEN_MINUTES)
    second = await commands.run("make", TEN_MINUTES)

    assert first.ending == CommandExited(2, "broke\n")
    assert (first.output_file, second.output_file) == (
        OutputFile("/tmp/orbit-output-1.txt", 6),
        OutputFile("/tmp/orbit-output-2.txt", 6),
    )
    assert rig.checkouts.written == []


async def test_a_commands_output_past_the_cut_comes_back_with_only_its_ends() -> None:
    rig = Rig()
    big = "HEAD" + "x" * (5 * 1024 * 1024) + "TAIL"
    rig.steps.outcome = StepPassed(big)

    run = await rig.commands().run("cat big.log", TEN_MINUTES)

    assert isinstance(run.ending, CommandExited)
    assert run.ending.output.startswith("HEAD") and run.ending.output.endswith("TAIL")
    assert len(run.ending.output.encode()) < MAX_COMMAND_OUTPUT_BYTES + 100
    assert run.output_file == OutputFile("/tmp/orbit-output-1.txt", len(big))
    assert rig.checkouts.files[f"{TMP}/orbit-output-1.txt"] == big.encode()


async def test_a_command_exiting_one_without_printing_ends_with_an_empty_output_file() -> None:
    rig = Rig()
    rig.steps.outcome = classify_step_exit(1, "")

    run = await rig.commands().run("grep -q foo a.txt", TEN_MINUTES)

    assert run.ending == CommandExited(1, "")
    assert run.output_file == OutputFile("/tmp/orbit-output-1.txt", 0)


async def test_a_commands_output_file_that_cant_be_read_leaves_its_steps_own_output() -> None:
    rig = Rig()
    rig.checkouts.ends_failure = "not its own"

    run = await rig.commands().run("ls", TEN_MINUTES)

    assert run.ending == CommandExited(0, "")
    assert run.output_file is None


async def test_a_command_reports_its_wait_for_memory_its_start_and_its_run() -> None:
    rig = Rig()

    run = await rig.commands().run("ls", TEN_MINUTES)

    assert run.times == CommandTimes(
        waiting=timedelta(seconds=1), starting=timedelta(seconds=1), running=timedelta(seconds=1)
    )


async def test_an_unstarted_command_reports_only_its_wait() -> None:
    rig = Rig(start_failure="no space")

    run = await rig.commands().run("ls", TEN_MINUTES)

    assert run == CommandRun(
        CommandUnstarted("no space"),
        CommandTimes(timedelta(seconds=1), timedelta(seconds=1), timedelta()),
        None,
    )


class NotedMemory(ContainerMemory):
    def __init__(self) -> None:
        super().__init__(MemoryGate("as_today", DEFAULT_MEMORY_SIZES, None))
        self.holds: list[tuple[str, str, str | None, Memory | None, MemoryHolding]] = []

    @asynccontextmanager
    async def hold(
        self,
        group: str,
        member: str,
        asker: str | None,
        limit: Memory | None,
        holding: MemoryHolding,
    ) -> AsyncIterator[None]:
        self.holds.append((group, member, asker, limit, holding))
        yield


async def test_a_commands_memory_is_held_as_a_forge_pods_ranked_ahead_lending_nothing() -> None:
    memory = NotedMemory()

    async with hold_command_memory(memory, "w1", "session-1", "task-7")(convert_megabytes(4096)):
        pass

    assert memory.holds == [
        ("w1", "session-1", "task-7", convert_megabytes(4096), COMMAND_HOLDING),
    ]
    assert MemoryHolding("ahead", "pod", "lends_nothing", COMMAND_WORK) == COMMAND_HOLDING


SECRET_LINE = "deploy --token hunter2"

SECRET_OUTPUT = "hunter2 accepted, café\n"


async def trace_of(rig: Rig, timeout: timedelta = TEN_MINUTES) -> RecordedSpan:
    telemetry = RecordingTelemetry()
    await trace_command(telemetry, rig.commands().run(SECRET_LINE, timeout))
    [span] = telemetry.named(SpanName.POD_COMMAND)
    return span


def is_secret_in(span: RecordedSpan) -> bool:
    texts = [str(value) for value in span.attributes.values()]
    return any(secret in text for text in texts for secret in ("hunter2", "café", "deploy"))


async def test_a_commands_span_holds_its_wait_start_and_run_its_status_and_output_size() -> None:
    rig = Rig(clock=SteppedClock(0, 2, 5, 9))
    rig.steps.outcome = StepFailed(SECRET_OUTPUT, exit_status=1)

    span = await trace_of(rig)

    assert span.attributes == {
        AttributeKey.POD_COMMAND_WAIT_SECONDS: 2.0,
        AttributeKey.POD_COMMAND_START_SECONDS: 3.0,
        AttributeKey.POD_COMMAND_RUN_SECONDS: 4.0,
        AttributeKey.POD_COMMAND_ENDING: "exited",
        AttributeKey.POD_COMMAND_EXIT_STATUS: 1,
        AttributeKey.POD_COMMAND_OUTPUT_BYTES: len(SECRET_OUTPUT.encode()),
    }
    assert span.ends == [None]
    assert not is_secret_in(span)


async def test_an_unstarted_commands_span_holds_its_wait_and_no_status_or_output() -> None:
    rig = Rig(start_failure="hunter2 couldn't start")

    span = await trace_of(rig)

    assert span.attributes[AttributeKey.POD_COMMAND_ENDING] == "unstarted"
    assert AttributeKey.POD_COMMAND_EXIT_STATUS not in span.attributes
    assert AttributeKey.POD_COMMAND_OUTPUT_BYTES not in span.attributes
    assert not is_secret_in(span)


async def test_a_command_killed_for_memory_has_its_ending_and_output_size_on_its_span() -> None:
    rig = Rig()
    rig.steps.outcome = StepKilled(SECRET_OUTPUT)

    span = await trace_of(rig)

    assert span.attributes[AttributeKey.POD_COMMAND_ENDING] == "killed_for_memory"
    assert span.attributes[AttributeKey.POD_COMMAND_OUTPUT_BYTES] == len(SECRET_OUTPUT.encode())
    assert AttributeKey.POD_COMMAND_EXIT_STATUS not in span.attributes


async def test_a_command_past_its_timeout_has_timed_out_on_its_span() -> None:
    rig = Rig()
    rig.steps.gate = asyncio.Event()
    rig.sleep.gate.set()

    span = await trace_of(rig)

    assert span.attributes[AttributeKey.POD_COMMAND_ENDING] == "timed_out"
    assert span.attributes[AttributeKey.POD_COMMAND_OUTPUT_BYTES] == 0


async def test_a_command_cancelled_mid_run_ends_its_span_cancelled_without_times() -> None:
    rig = Rig()
    rig.steps.gate = asyncio.Event()
    telemetry = RecordingTelemetry()
    running = asyncio.create_task(
        trace_command(telemetry, rig.commands().run(SECRET_LINE, TEN_MINUTES))
    )
    await eventually(lambda: rig.steps.runs != [])

    running.cancel()

    with pytest.raises(asyncio.CancelledError):
        await running
    [span] = telemetry.named(SpanName.POD_COMMAND)
    assert span.attributes == {AttributeKey.POD_COMMAND_ENDING: "cancelled"}
    assert (span.ends, span.errors) == ([None], [])
