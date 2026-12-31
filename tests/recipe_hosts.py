from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitat_waits import NEED_WAIT_LIMIT
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.recipes import RecipeImage
from orbit.protocol import UNSETTLED_STATUSES, AddTask, RunTasks, Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import Call, FakeStore, Script, send
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import ON, builder_tasks, built, detection_of, opening
from tests.held_calls import LengthSleep
from tests.recipe_trees import CommittingTree
from tests.waiting import eventually

LISTED = ON.model_copy(update={"pod_commands": ("w1",)})
CODEC = TaskSpec(prompt="Add the protobuf codec.", settings=Settings(workspace_level="shell"))
COPY = "/state/checkouts/w1/copy-1"
BASE_DOCKERFILE = "FROM wolfi-base\n"
PROTOC = "FROM wolfi-base\nRUN apk add protoc\n"
BASE_FILES = {
    "Dockerfile": BASE_DOCKERFILE,
    "uv.lock": "lock\n",
    "pyproject.toml": "[project]\n",
    "src/main.py": "x = 1\n",
}
NEW_HABITAT = "sha256:habitat-protoc"
NEW_SLICE = "sha256:slice-protoc"


@dataclass
class Rig:
    """A host whose coder asks for protoc and whose builder proposes it, with what each script
    saw: the builder's ``builder_replies``, each command's ``command_replies``, and the recipe
    images kept and the record as the coder's rerun started, ``kept`` and ``record_at_rerun``."""

    session: WorkspaceHost
    store: FakeStore
    tree: CommittingTree
    checkouts: WrittenCheckouts
    runtime: FakeBuildRuntime
    steps: PlacedSteps
    builder_replies: list[str] = field(default_factory=list)
    command_replies: list[str] = field(default_factory=list)
    kept: tuple[RecipeImage, ...] = ()
    record_at_rerun: HabitatRecord | None = None

    @property
    def record(self) -> HabitatRecord:
        record = detection_of(self.session).record
        assert record is not None
        return record

    def images_of(self, step: str) -> list[tuple[str, str]]:
        started = dict(self.runtime.started)
        return [
            (run.root, started[run.place.container_id].image)
            for run in self.steps.runs
            if run.name == step
        ]


def asks() -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("needs_habitat", needs=["protoc"], reason="It compiles .proto files.")
        return "completed"

    return script


def proposes(rig: list[Rig], dockerfile: str = PROTOC) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        made = rig[0]
        made.runtime.habitat_id, made.runtime.slice_id = NEW_HABITAT, NEW_SLICE
        made.checkouts.copy_changes[COPY] = {"Dockerfile": dockerfile}
        reply = await call("propose_habitat", dockerfile_path="Dockerfile", notes="Adds protoc.")
        made.builder_replies.append(reply.text)
        return "completed"

    return script


def commands(rig: list[Rig]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        made = rig[0]
        made.kept, made.record_at_rerun = made.store.recipe_images, made.record
        reply = await call("run_command", command="protoc --version")
        made.command_replies.append(reply.text)
        await call("complete_task", summary="Add the codec")
        return "completed"

    return script


def make_rig(scripts: tuple[Script, ...], made: list[Rig], **options: Any) -> Rig:
    checkouts: WrittenCheckouts = options.pop("checkouts", WrittenCheckouts())
    runtime = FakeBuildRuntime()
    steps: PlacedSteps = options.pop("steps", PlacedSteps())
    options.setdefault("sleep", LengthSleep(NEED_WAIT_LIMIT))
    tree = CommittingTree(checkouts, BASE_FILES)
    session, store, _ = opening(
        runtime,
        steps,
        tree=tree,
        scripts=scripts,
        checkouts=checkouts,
        habitats=options.pop("habitats", LISTED),
        **options,
    )
    rig = Rig(session, store, tree, checkouts, runtime, steps)
    made.append(rig)
    return rig


async def asked_and_proven(
    habitats: object = LISTED,
    *later: Script,
    rerun: Callable[[list[Rig]], Script] = commands,
    **options: Any,
) -> Rig:
    """A host whose coder asks for protoc, its call waiting out its limit at once so the run
    pauses, whose builder proposes a Dockerfile adding it, and whose coder then reruns as
    ``rerun`` scripts it, by default running a command and
    completing, followed by the ``later`` scripts' agents; returned once the coder's task has
    ended."""
    made: list[Rig] = []
    scripts = (asks(), proposes(made), rerun(made), *later)
    rig = make_rig(scripts, made, habitats=habitats, **options)
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await eventually(lambda: [t.status for t in builder_tasks(rig.session)] == ["completed"])
    await eventually(lambda: rig.session._board.get("1").status not in UNSETTLED_STATUSES)
    return rig
