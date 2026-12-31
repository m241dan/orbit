import asyncio
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, Merge
from orbit.agent.application.verifier import Verification
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.proofs import ALREADY_FIXED, Proof
from orbit.agent.domain.recipes import UNPROVEN_RECIPE, RecipeImage, name_recipe, read_recipe
from orbit.agent.domain.verification import StepOutcome, StepPassed, VerificationStep
from orbit.protocol import (
    FINAL_STATUSES,
    PROVER,
    AddTask,
    RunTasks,
    Settings,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROOMY_HABITAT,
    Call,
    FakeStore,
    FakeTree,
    Script,
    habitat_detecting_of,
    keep_proven,
    run,
    send,
    served,
    session_for,
)
from tests.command_scenarios import LISTED, SMOKE, UNLISTED, WORKSPACE
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR
from tests.local_runtime import LocalRuntime
from tests.waiting import eventually

SHELL = Settings(workspace_level="shell")
PROTOC = "FROM wolfi-base\nRUN apk add protoc\n"
RECIPE_FILES: dict[str, str | None] = {"Dockerfile": PROTOC}
RECIPE_SLICE = "sha256:slice-protoc"
STORED = RecipeImage(
    name_recipe(read_recipe(RECIPE_FILES)),
    "sha256:habitat-protoc",
    RECIPE_SLICE,
    (),
    3,
    "s-earlier",
    "1",
    RECIPE_FILES,
    name_recipe(read_recipe({})),
    "Dockerfile",
    None,
)


@dataclass
class ImagedSteps:
    """A step runner passing every step, noting each one's name, root and container."""

    runs: list[tuple[str, str, str]] = field(default_factory=list)

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs.append((step.name, root, place.container_id))
        return StepPassed("ok")


@dataclass
class Opened:
    host: WorkspaceHost
    plane: ControlPlane
    runtime: LocalRuntime
    checkouts: FakeCheckouts
    tree: FakeTree
    steps: ImagedSteps
    replies: list[str] = field(default_factory=list)

    @property
    def repository_slice(self) -> str | None:
        record = self.host._habitat.record
        return None if record is None else record.slice_digest

    def images(self) -> list[tuple[str, str]]:
        started = {container_id: spec.image for container_id, spec in self.runtime.started}
        return [(name, started[container_id]) for name, _, container_id in self.steps.runs]


def commands(replies: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append((await call("run_command", command="protoc --version")).text)
        await call("complete_task", summary="Add the codec")
        return "completed"

    return script


async def opened(scripts: tuple[Script, ...], replies: list[str], **options: Any) -> Opened:
    """A started control plane over a host for :data:`WORKSPACE` whose store keeps
    :data:`STORED`, as a restarted orbit finds it, and whose coder's checkout carries its
    recipe."""
    runtime, tree, checkouts, steps = LocalRuntime(), FakeTree(), FakeCheckouts(), ImagedSteps()
    tree.merges = list(options.pop("merges", ()))
    store = FakeStore(workspace_id=WORKSPACE)
    store.recipe_images = (STORED,)
    store.recipe_image_read_failure = options.pop("read_failure", None)
    keep_proven(WORKSPACE, {"store": store, "tree": tree})
    checkouts.copy_changes[FakeTree.path] = dict(options.pop("carried", RECIPE_FILES))
    host, _, _ = session_for(
        *scripts,
        workspace_id=WORKSPACE,
        habitats=options.pop("habitats", LISTED),
        habitat_runtime=runtime,
        habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR),
        store=store,
        tree=tree,
        verification=Verification(steps),
        task_checks=(SMOKE,),
        **options,
    )
    plane = served(
        host,
        parts=PlaneParts(habitat=replace(ROOMY_HABITAT, container_capacity=runtime.find_capacity)),
    )
    await plane.start()
    await eventually(lambda: not habitat_detecting_of(host).running, poll=0)
    store.recipe_image_read_failure = None
    return Opened(host, plane, runtime, checkouts, tree, steps, replies)


async def ran(scripts: tuple[Script, ...], task: TaskSpec, **options: Any) -> Opened:
    replies: list[str] = []
    made = await opened(scripts, replies, **options)
    try:
        await asyncio.wait_for(run(made.host, task), 10)
    finally:
        await made.plane.close()
    return made


CODER_TASK = TaskSpec(prompt="Add the codec.", settings=SHELL)


async def test_after_a_restart_a_coders_work_carrying_a_proven_recipe_runs_on_its_image() -> None:
    replies: list[str] = []
    made = await ran((commands(replies),), CODER_TASK)

    assert replies[0].startswith("Exit status 0.")
    assert made.images() == [("command", RECIPE_SLICE), ("Smoke", RECIPE_SLICE)]


async def test_after_a_restart_work_rechecked_at_its_landing_runs_on_its_recipes_image() -> None:
    replies: list[str] = []
    made = await ran((commands(replies),), CODER_TASK, merges=(Merge("rebased"),))

    assert made.images() == [
        ("command", RECIPE_SLICE),
        ("Smoke", RECIPE_SLICE),
        ("Smoke", RECIPE_SLICE),
    ]


async def test_work_carrying_the_bases_recipe_runs_on_the_repositorys_image() -> None:
    replies: list[str] = []
    made = await ran((commands(replies),), CODER_TASK, carried={"src/codec.py": "x = 1\n"})

    repository = made.repository_slice
    assert repository is not None and repository != RECIPE_SLICE
    assert made.images() == [("command", repository), ("Smoke", repository)]


def move_the_bases_recipe(made: Opened) -> None:
    """Move the base to a commit changing its Dockerfile, the coder's checkout left sharing the
    old base with it, as a builder's proposal landing after the checkout caught up leaves it."""
    tree = made.tree
    made.checkouts.starts[FakeTree.path] = tree.base
    tree.tracked["moved"] = ["Dockerfile"]
    tree.files["moved", "Dockerfile"] = "FROM wolfi-base\nRUN apk add go\n"
    tree.base = "moved"


async def test_a_coders_checks_run_on_the_repositorys_image_after_the_base_moves_its_recipe() -> (
    None
):
    replies: list[str] = []
    made = await opened((commands(replies),), replies, carried={"src/codec.py": "x = 1\n"})
    move_the_bases_recipe(made)
    try:
        await asyncio.wait_for(run(made.host, CODER_TASK), 10)
    finally:
        await made.plane.close()

    repository = made.repository_slice
    assert replies[0].startswith("Exit status 0.")
    assert repository is not None
    assert made.images() == [("command", repository), ("Smoke", repository)]


async def test_work_carrying_an_unproven_recipe_is_refused_naming_needs_habitat() -> None:
    replies: list[str] = []
    unproven = {"Dockerfile": "FROM wolfi-base\nRUN apk add go\n"}
    made = await ran((commands(replies),), CODER_TASK, carried=unproven)

    assert replies[0] == f"The command couldn't start: {UNPROVEN_RECIPE}"
    assert made.images() == []


async def test_an_unlisted_workspaces_work_runs_on_the_repositorys_image_whatever_it_carries() -> (
    None
):
    replies: list[str] = []
    made = await ran((commands(replies),), CODER_TASK, habitats=UNLISTED)

    assert made.images() == [("Smoke", made.repository_slice)]


PROVER_COPY = "/state/checkouts/w1/copy-1"


def proves(replies: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append((await call("run_command", command="protoc --version")).text)
        return "completed"

    return script


async def test_a_prover_whose_copy_carries_a_proven_recipe_keeps_the_repositorys_image() -> None:
    replies: list[str] = []
    made = await opened((proves(replies),), replies)
    try:
        made.checkouts.copy_changes[PROVER_COPY] = RECIPE_FILES
        task = TaskSpec(prompt="Prove the finding.", role=PROVER, settings=SHELL)
        await send(made.host, AddTask(task=task))
        await send(made.host, RunTasks())
        await eventually(lambda: len(replies) == 1)
    finally:
        await made.plane.close()

    assert replies[0].startswith("Exit status 0.")
    assert [root for _, root, _ in made.steps.runs] == [PROVER_COPY]
    assert made.images() == [("command", made.repository_slice)]


async def test_recipe_images_unread_as_the_workspace_opens_are_read_on_the_next_ask() -> None:
    replies: list[str] = []
    made = await ran((commands(replies),), CODER_TASK, read_failure="database locked")

    assert made.images() == [("command", RECIPE_SLICE), ("Smoke", RECIPE_SLICE)]


async def test_a_work_lane_run_in_a_copy_carrying_a_proven_recipe_keeps_the_repositorys_image() -> (
    None
):
    replies: list[str] = []
    made = await opened((commands(replies),), replies)
    try:
        made.checkouts.copy_changes[PROVER_COPY] = RECIPE_FILES
        task = TaskSpec(prompt="Try it.", role="experimenter", settings=SHELL)
        await asyncio.wait_for(run(made.host, task), 10)
    finally:
        await made.plane.close()

    assert [root for _, root, _ in made.steps.runs] == [PROVER_COPY]
    assert made.images() == [("command", made.repository_slice)]


def proof_of(session_id: str) -> Proof:
    return Proof(
        session_id=session_id,
        batch="batch-1",
        finding="F1",
        commit="c1",
        kind="test",
        files={"spec/bug-regression/test_codec.py": "def test_codec():\n    assert False\n"},
        command=("uv", "run", "pytest", "spec/bug-regression/test_codec.py"),
        place=None,
        note="Why.",
        output="1 failed",
        at=datetime(2026, 3, 14, tzinfo=UTC),
        task="1",
    )


async def test_a_proof_a_coders_work_carries_runs_first_on_its_checkouts_recipe_image() -> None:
    replies: list[str] = []
    made = await opened((commands(replies),), replies)
    try:
        store = made.host._store
        await store.save_proof(proof_of(made.host._keeper.id))
        await send(made.host, AddTask(task=CODER_TASK))
        await send(made.host, RunTasks())
        await eventually(lambda: made.host._board.get("1").status in FINAL_STATUSES)
    finally:
        await made.plane.close()

    assert made.host._board.get("1").reason == ALREADY_FIXED
    assert made.images() == [("Proof F1 of batch-1", RECIPE_SLICE)]
