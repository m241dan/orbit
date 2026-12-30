import asyncio
from dataclasses import replace

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.control_plane import PlaneParts
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.run_mounts import RunMounts
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.containers import WORKSPACE_LABEL
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.turn_specs import TASK_LABEL
from orbit.protocol import Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import (
    ROOMY_HABITAT,
    Call,
    FakeHost,
    board_of,
    checking,
    desk_of,
    find_no_uploads,
    run,
    served,
    session_for,
)
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, FakeIdentityStates, PlacedSteps
from tests.habitat_hosts import LINT, MIRROR, ON, TRACKED, built, tree_tracking
from tests.waiting import eventually

WORKSPACE = "w1"
BOOTSTRAP_IMAGE = "localhost/orbit-bootstrap:latest"


class CheckingCoder:
    def __init__(self) -> None:
        self.replies: list[str] = []

    async def play(self, call: Call) -> TurnEndReason:
        for tool, arguments in (
            ("get_task", {}),
            ("run_check", {"step": LINT.name}),
            ("complete_task", {"summary": "Add a flag"}),
        ):
            self.replies.append(str(await call(tool, **arguments)))
        return "completed"


def contained(
    runtime: FakeBuildRuntime,
    steps: PlacedSteps,
    coder: CheckingCoder,
    habitats: HabitatSettings = ON,
) -> WorkspaceHost:
    slices = BootstrapSlices(runtime, habitats.tools_image, {WORKSPACE_LABEL: WORKSPACE})
    session, _, _ = session_for(
        coder.play,
        tree=tree_tracking(*TRACKED),
        workspace_id=WORKSPACE,
        habitats=habitats,
        habitat_runtime=runtime,
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), MIRROR),
        verification=checking((LINT,), steps),
        host=FakeHost(),
        mounts=RunMounts(WORKSPACE, FakeCheckouts(), MIRROR, find_no_uploads),
        gateway=GatewayLink(runtime, "orbit", WORKSPACE),
        containers=TurnContainers(FakeIdentityStates(), slices, BOOTSTRAP_IMAGE),
    )
    served(
        session,
        parts=PlaneParts(habitat=replace(ROOMY_HABITAT, container_capacity=runtime.find_capacity)),
    )
    return session


def turn_containers(runtime: FakeBuildRuntime) -> list[str]:
    return [container for container, spec in runtime.started if TASK_LABEL in spec.labels]


async def test_a_turn_holding_the_whole_capacity_runs_its_own_check_and_verification() -> None:
    runtime, steps, coder = FakeBuildRuntime(), PlacedSteps(), CheckingCoder()
    runtime.memory_capacity = convert_megabytes(ON.memory_mb)
    session = contained(runtime, steps, coder)
    await built(session)
    proofs = len(steps.runs)

    await asyncio.wait_for(run(session), 10)

    assert [step.name for step in steps.runs[proofs:]] == [LINT.name, LINT.name]
    assert len(coder.replies) == 3 and LINT.name in coder.replies[1]
    assert [state.status for state in board_of(session).tasks] == ["completed"]
    [turn] = turn_containers(runtime)
    desk = desk_of(session)
    assert desk is not None
    await eventually(lambda: turn in runtime.stopped and desk.running == ())
    assert session.container_memory.find_waits(WORKSPACE, session.saved_session.id) == ()
    await session.close()


async def test_a_shell_turn_and_its_check_both_have_memory_mb_whatever_the_other_sizes() -> None:
    habitats = ON.model_copy(
        update={"memory_mb": 3000, "agent_memory_mb": 1500, "reader_memory_mb": 700}
    )
    runtime, steps, coder = FakeBuildRuntime(), PlacedSteps(), CheckingCoder()
    runtime.memory_capacity = convert_megabytes(3000)
    session = contained(runtime, steps, coder, habitats)
    await built(session)
    started = len(runtime.started)

    shell = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))
    await asyncio.wait_for(run(session, shell), 10)

    assert [spec.memory for _, spec in runtime.started[started:]] == [convert_megabytes(3000)] * 3
    assert len(coder.replies) == 3 and LINT.name in coder.replies[1]
    await session.close()
