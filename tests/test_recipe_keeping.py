from dataclasses import dataclass, field, replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.recipes import RecipeImage, name_recipe, read_recipe
from orbit.protocol import UNSETTLED_STATUSES, AddTask, RunTasks, Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import Call, FakeStore, FakeTree, Script, gives_up, send, work_lane_of
from tests.habitat_fakes import (
    HABITAT_ID,
    SLICE_ID,
    FakeBuildRuntime,
    PlacedSteps,
    WrittenCheckouts,
)
from tests.habitat_hosts import (
    ON,
    TRACKED,
    builder_tasks,
    built,
    detection_of,
    opening,
    tree_tracking,
)
from tests.waiting import eventually

LISTED = ON.model_copy(update={"pod_commands": ("w1",)})
CODEC = TaskSpec(prompt="Add the protobuf codec.", settings=Settings(workspace_level="shell"))
COPY = "/state/checkouts/w1/copy-1"
BASE_DOCKERFILE = "FROM wolfi-base\n"
PROTOC = "FROM wolfi-base\nRUN apk add protoc\n"
NEW_HABITAT = "sha256:habitat-protoc"
NEW_SLICE = "sha256:slice-protoc"
KEPT_REPLY = (
    "Orbit proved your habitat and gave it to task 1, which asked for it; it lands with that"
    " task's change. End your turn now."
)
LANDED_REPLY = "Orbit proved your habitat and landed it. End your turn now."


@dataclass
class Rig:
    session: WorkspaceHost
    store: FakeStore
    tree: FakeTree
    checkouts: WrittenCheckouts
    runtime: FakeBuildRuntime
    steps: PlacedSteps
    builder_replies: list[str] = field(default_factory=list)
    command_replies: list[str] = field(default_factory=list)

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


def proposes(rig: list[Rig]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        made = rig[0]
        made.runtime.habitat_id, made.runtime.slice_id = NEW_HABITAT, NEW_SLICE
        made.checkouts.copy_changes[COPY] = {"Dockerfile": PROTOC}
        reply = await call("propose_habitat", dockerfile_path="Dockerfile", notes="Adds protoc.")
        made.builder_replies.append(reply.text)
        return "completed"

    return script


def commands(rig: list[Rig]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        reply = await call("run_command", command="protoc --version")
        rig[0].command_replies.append(reply.text)
        await call("complete_task", summary="Add the codec")
        return "completed"

    return script


async def asked_and_proven(habitats: object = LISTED) -> Rig:
    """A host whose coder asks for protoc, whose builder proposes a Dockerfile adding it, and
    whose coder then runs a command and completes; returned once the coder's task has ended."""
    made: list[Rig] = []
    tree = tree_tracking(*TRACKED)
    tree.files[tree.base, "Dockerfile"] = BASE_DOCKERFILE
    checkouts, runtime, steps = WrittenCheckouts(), FakeBuildRuntime(), PlacedSteps()
    session, store, _ = opening(
        runtime,
        steps,
        tree=tree,
        scripts=(asks(), proposes(made), commands(made)),
        checkouts=checkouts,
        habitats=habitats,
    )
    made.append(Rig(session, store, tree, checkouts, runtime, steps))
    await built(session)
    await send(session, AddTask(task=CODEC))
    await send(session, RunTasks())
    await eventually(lambda: [t.status for t in builder_tasks(session)] == ["completed"])
    await eventually(lambda: session._board.get("1").status not in UNSETTLED_STATUSES)
    return made[0]


async def test_a_listed_coders_need_is_proven_kept_and_not_landed() -> None:
    rig = await asked_and_proven()

    assert rig.builder_replies == [KEPT_REPLY]
    assert (rig.record.habitat_digest, rig.record.slice_digest) == (HABITAT_ID, SLICE_ID)
    assert rig.store.habitat_kept is not None
    assert rig.store.habitat_kept.slice_digest == SLICE_ID
    assert rig.tree.landed == []
    [image] = rig.store.recipe_images
    files = {"Dockerfile": PROTOC}
    assert image.name == name_recipe(read_recipe(files))
    assert (image.habitat_digest, image.slice_digest) == (NEW_HABITAT, NEW_SLICE)
    assert (image.session_id, image.task_id, dict(image.files)) == (
        rig.session._keeper.id,
        "1",
        files,
    )
    assert image.proof_id == rig.store.last_proof_id
    assert [image for _, image in rig.images_of("Tests")][:2] == [SLICE_ID, NEW_SLICE]
    assert {NEW_HABITAT, NEW_SLICE, HABITAT_ID, SLICE_ID} <= set(rig.runtime.images)
    await rig.session.close()


async def test_the_coders_rerun_has_the_recipe_in_its_checkout_and_runs_on_its_image() -> None:
    rig = await asked_and_proven()

    assert (FakeTree.path, {"Dockerfile": PROTOC}) in rig.checkouts.written
    assert rig.session._board.get("1").status == "completed"
    assert rig.command_replies[0].startswith("Exit status 0.")
    assert rig.images_of("command") == [(FakeTree.path, NEW_SLICE)]
    assert [image for root, image in rig.images_of("Tests") if root == FakeTree.path] == [NEW_SLICE]
    await rig.session.close()


async def test_an_unlisted_workspaces_need_lands_the_proposal_as_today() -> None:
    rig = await asked_and_proven(ON)

    assert rig.builder_replies == [LANDED_REPLY]
    assert (rig.record.habitat_digest, rig.record.slice_digest) == (NEW_HABITAT, NEW_SLICE)
    assert rig.store.recipe_images == ()
    assert all(path != FakeTree.path for path, _ in rig.checkouts.written)
    await rig.session.close()


async def paused() -> WorkspaceHost:
    tree = tree_tracking(*TRACKED)
    tree.files[tree.base, "Dockerfile"] = BASE_DOCKERFILE
    session, _, _ = opening(
        FakeBuildRuntime(),
        PlacedSteps(),
        tree=tree,
        scripts=(asks(), gives_up),
        checkouts=WrittenCheckouts(),
        habitats=LISTED,
    )
    await built(session)
    await send(session, AddTask(task=CODEC))
    await send(session, RunTasks())
    await eventually(lambda: [t.status for t in builder_tasks(session)] == ["gave_up"])
    return session


async def test_a_recipe_kept_for_another_task_or_session_leaves_the_run_paused() -> None:
    session = await paused()
    image = RecipeImage("recipe:x", NEW_HABITAT, NEW_SLICE, (), 1, session._keeper.id, "1", {})

    await session._see_recipe(replace(image, session_id="another"))
    await session._see_recipe(replace(image, task_id="9"))

    lane = work_lane_of(session)
    assert lane is not None and lane.habitat_wait is not None
    assert lane.habitat_wait.state == "paused"
    assert session._board.get("1").status == "pending"
    await session.close()
