import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.habitat_parts import LockHold, build_habitat_parts
from orbit.agent.application.ports import ContainerPlace, Reply, StepRunner
from orbit.agent.application.verifier import Verification
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.verification import (
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.protocol import Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import (
    Call,
    FakeStore,
    FakeTree,
    Script,
    ScriptedLauncher,
    keep_proven,
    run,
    served,
    session_for,
)
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_HABITATS, LOCAL_MIRROR
from tests.local_runtime import LocalRuntime
from tests.pod_command_fakes import redirect_output

WORKSPACE = "w1"
SMOKE = VerificationStep("Smoke", ("smoke",))
SHELL_TASK = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))
LISTED = LOCAL_HABITATS.model_copy(
    update={"memory_mb": 3000, "agent_memory_mb": 1500, "pod_commands": (WORKSPACE,)}
)
UNLISTED = LOCAL_HABITATS.model_copy(update={"memory_mb": 3000, "agent_memory_mb": 1500})


@dataclass
class RecordedSteps:
    """A step runner recording each step, answering a command's with :attr:`command_outcome`,
    its output written to its file in :attr:`checkouts` as :func:`redirect_output` writes it,
    and every other with a pass."""

    command_outcome: StepOutcome = field(default_factory=lambda: StepPassed("hi\n"))
    steps: list[VerificationStep] = field(default_factory=list)
    checkouts: FakeCheckouts = field(default_factory=FakeCheckouts)

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.steps.append(step)
        if step.command[0] != "sh":
            return StepPassed("ok")
        return redirect_output(place, self.command_outcome, self.checkouts)


@dataclass
class CommandingCoder:
    """A coder calling ``run_command`` with :attr:`arguments` between getting its task and
    completing it, its reply kept in :attr:`replies`."""

    arguments: dict[str, Any] = field(default_factory=lambda: {"command": "echo hi"})
    replies: list[Reply] = field(default_factory=list)

    async def play(self, call: Call) -> TurnEndReason:
        await call("get_task")
        self.replies.append(await call("run_command", **self.arguments))
        await call("complete_task", summary="Add a flag")
        return "completed"


@dataclass
class Scenario:
    host: WorkspaceHost
    launcher: ScriptedLauncher
    runtime: LocalRuntime
    plane: ControlPlane


async def start(
    scripts: Script | Sequence[Script],
    run_step: StepRunner,
    habitats: HabitatSettings,
    **options: Any,
) -> Scenario:
    """A started control plane over a workspace host for ``WORKSPACE`` with a proven habitat,
    its coders playing ``scripts``, one per launch, its steps run by ``run_step``, and its memory
    gated as ``habitats`` says; ``options`` go to :func:`session_for`."""
    runtime = LocalRuntime()
    tree = FakeTree()
    store = keep_proven(WORKSPACE, {"store": FakeStore(workspace_id=WORKSPACE), "tree": tree})
    host, _, launcher = session_for(
        *(scripts if isinstance(scripts, Sequence) else (scripts,)),
        workspace_id=WORKSPACE,
        habitats=habitats,
        habitat_runtime=runtime,
        store=store,
        tree=tree,
        verification=Verification(run_step),
        task_checks=(SMOKE,),
        **{"habitat_checkouts": HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR), **options},
    )
    plane = served(
        host,
        parts=PlaneParts(
            habitat=build_habitat_parts(runtime, habitats, RegistryPlan(), LockHold.READ)
        ),
    )
    await plane.start()
    return Scenario(host, launcher, runtime, plane)


async def run_scenario(
    coder: CommandingCoder,
    steps: RecordedSteps,
    habitats: HabitatSettings = LISTED,
    task: TaskSpec = SHELL_TASK,
    **options: Any,
) -> Scenario:
    scenario = await start(
        coder.play,
        steps,
        habitats,
        **{"habitat_checkouts": HabitatCheckouts(steps.checkouts, LOCAL_MIRROR), **options},
    )
    try:
        await asyncio.wait_for(run(scenario.host, task), 10)
    finally:
        await scenario.plane.close()
    return scenario
