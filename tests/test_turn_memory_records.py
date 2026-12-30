import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta

from orbit.agent.application.ports import KilledForMemory
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.cgroup_memory import MemoryPeaks
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.turn_memory import TurnMemory
from orbit.protocol import Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import (
    START,
    Call,
    FakeStore,
    Script,
    board,
    claims_done,
    fails_to_start,
    plan,
    run,
    session_for,
)
from tests.background_fakes import FakeClock
from tests.habitat_path import LOCAL_HABITATS
from tests.local_runtime import LocalRuntime

PEAKS = MemoryPeaks(convert_megabytes(1800), convert_megabytes(64), 4)

HABITATS = LOCAL_HABITATS.model_copy(update={"memory_mb": 3000})

SHELL_TASK = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))


@dataclass
class Recording:
    """A session recording its turns' memory in ``store``, on ``clock``, its runtime reporting
    :data:`PEAKS` for every container."""

    runtime: LocalRuntime = field(default_factory=LocalRuntime)
    store: FakeStore = field(default_factory=lambda: FakeStore(workspace_id="w1"))
    clock: FakeClock = field(default_factory=lambda: FakeClock(START))

    def __post_init__(self) -> None:
        self.runtime.memory_use = PEAKS

    def start(self, *scripts: Script, planner_turns: Sequence[Script] = ()) -> WorkspaceHost:
        session, _, launcher = session_for(
            *scripts,
            workspace_id="w1",
            store=self.store,
            habitat_runtime=self.runtime,
            clock=self.clock,
            path_habitats=HABITATS,
        )
        launcher.planner_turns = list(planner_turns)
        return session

    async def run(self, *scripts: Script) -> list[str]:
        session = self.start(*scripts)
        events = await asyncio.wait_for(run(session, SHELL_TASK), 5)
        await session.close()
        return [task.status for task in board(events)]

    async def work_for_seven_minutes(self, call: Call) -> TurnEndReason:
        await call("get_task")
        self.clock.move_on(timedelta(minutes=7))
        await call("complete_task", summary="done")
        return "completed"


async def killed_for_memory(call: Call) -> TurnEndReason:
    await call("get_task")
    raise KilledForMemory("claude was killed for memory")


async def test_a_coders_turn_records_its_role_size_peaks_and_minutes() -> None:
    recording = Recording()

    statuses = await recording.run(recording.work_for_seven_minutes)

    assert statuses == ["completed"]
    assert recording.store.turn_memory == (
        TurnMemory(
            workspace_id="w1",
            role="coder",
            started_at=START,
            duration=timedelta(minutes=7),
            held=convert_megabytes(3000),
            peaks=PEAKS,
            killed="not_killed",
        ),
    )
    [read] = recording.runtime.memory_reads
    assert [container_id for container_id, _ in recording.runtime.started] == [read]


async def test_each_turn_killed_for_memory_records_it_killed() -> None:
    recording = Recording()

    await recording.run(killed_for_memory, killed_for_memory)

    assert [(turn.role, turn.killed) for turn in recording.store.turn_memory] == [
        ("coder", "killed"),
        ("coder", "killed"),
    ]


async def test_a_turn_that_fails_otherwise_still_records_it_not_killed() -> None:
    recording = Recording()

    statuses = await recording.run(fails_to_start)

    assert statuses == ["error"]
    assert [turn.killed for turn in recording.store.turn_memory] == ["not_killed"]


async def test_a_turn_whose_memory_cant_be_read_records_nothing_and_ends_as_it_would() -> None:
    recording = Recording()
    recording.runtime.memory_failure = "The runner isn't answering"

    statuses = await recording.run(claims_done)

    assert statuses == ["completed"]
    assert recording.store.turn_memory == ()
    assert len(recording.runtime.memory_reads) == 1


async def test_a_turn_whose_memory_cant_be_recorded_ends_as_it_would() -> None:
    recording = Recording()
    recording.store.turn_memory_failure = "the disk is full"

    statuses = await recording.run(claims_done)

    assert (statuses, recording.store.turn_memory) == (["completed"], ())


async def test_a_planners_turn_records_its_memory_too() -> None:
    recording = Recording()
    session = recording.start(planner_turns=[claims_done])

    await plan(session, "Plan a flag.")
    await session.close()

    assert [turn.role for turn in recording.store.turn_memory] == ["planner"]
