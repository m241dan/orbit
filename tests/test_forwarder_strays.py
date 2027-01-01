import asyncio
from collections.abc import AsyncIterator
from functools import partial

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.ports import AgentLaunch
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.stray_processes import ProcessIdentity, ProcessScan
from orbit.protocol import Event, Notice, TaskSpec, TurnEndReason
from tests.agent_fakes import RUN_PLACE, STEP, FakeHost, Steps, build_desk, local_step_images
from tests.claim_fakes import (
    RUNTIME,
    Call,
    FakeLiveProcesses,
    FedLauncher,
    Feed,
    Watch,
    completion,
    started,
)

FORWARDER = ProcessIdentity(pid=20, start_ticks=3, command="busybox tcpsvd", parent_pid=1)

CONNECTION = ProcessIdentity(pid=21, start_ticks=4, command="busybox nc", parent_pid=20)
"""The ``nc`` the forwarder forks for a connection to Orbit's tools after the baseline."""

AGENT_SHELL = ProcessIdentity(pid=30, start_ticks=2, command="bash", parent_pid=1)

AGENTS_NC = ProcessIdentity(pid=31, start_ticks=5, command="busybox nc", parent_pid=30)

BASELINE = RUNTIME | {FORWARDER, AGENT_SHELL}

REUSED = "Reused 1 of 1 check."


class Tree:
    async def __call__(self, root: str) -> str:
        return "edited"


class ForwardingLauncher(FedLauncher):
    """A Kiro turn's launcher, noting ``forwarders``, the processes it starts beside the agent,
    before the agent plays."""

    def __init__(
        self, host: FakeHost, watch: Watch, forwarders: tuple[ProcessIdentity, ...]
    ) -> None:
        super().__init__(host, passes_then_claims, watch)
        self.forwarders = forwarders

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        for forwarder in self.forwarders:
            launch.note_own_process(forwarder)
        async for event in super().run_agent(launch):
            yield event


async def passes_then_claims(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
    await call("get_task")
    feed(started("pass", "run_check"))
    await call("run_check")
    feed(completion())
    await call("complete_task", summary="done")
    return "completed"


async def notes_of_a_turn(
    forwarders: tuple[ProcessIdentity, ...], *scans: ProcessScan
) -> list[str]:
    events: list[Event] = []

    async def publish(event: Event) -> None:
        events.append(event)

    watch = Watch()
    host = FakeHost()
    live = FakeLiveProcesses(*scans)
    desk, _ = build_desk(
        publish,
        host=host,
        task_checks=(STEP,),
        launchers={CLAUDE: ForwardingLauncher(host, watch, forwarders)},
        container_scanner=lambda container_id: partial(live, container_id),
    )
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, publish)
    verifier = Verifier(Verification(Steps(True, True), Tree()), lambda: (STEP,), tasks, publish)
    verifier.images = local_step_images()
    run = watch.run = AgentRun(task_id, tasks, verifier, desk)
    await asyncio.wait_for(run.run("base", ".", place=RUN_PLACE), 10)
    return [event.message for event in events if isinstance(event, Notice)]


async def test_a_pass_is_reused_despite_the_connection_the_turns_forwarder_forked() -> None:
    notes = await notes_of_a_turn((FORWARDER,), BASELINE, BASELINE | {CONNECTION})

    assert REUSED in notes


async def test_an_nc_the_agent_started_outside_the_forwarder_still_stops_reuse() -> None:
    notes = await notes_of_a_turn((FORWARDER,), BASELINE, BASELINE | {CONNECTION, AGENTS_NC})

    assert REUSED not in notes
    assert any("processes were left running: busybox nc" in note for note in notes)


async def test_a_turn_that_never_learned_its_forwarder_counts_the_connection_as_a_stray() -> None:
    notes = await notes_of_a_turn((), BASELINE, BASELINE | {CONNECTION})

    assert REUSED not in notes
    assert any("processes were left running: busybox nc" in note for note in notes)
