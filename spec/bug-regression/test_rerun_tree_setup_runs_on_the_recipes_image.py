from dataclasses import dataclass, field
from datetime import timedelta

from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.protocol import UNSETTLED_STATUSES, AddTask, RunTasks, Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import Call, FakeTree, Script, send
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import ON, SETUP, TRACKED, builder_tasks, built, opening
from tests.waiting import eventually

LISTED = ON.model_copy(update={"pod_commands": ("w1",)})
CODEC = TaskSpec(prompt="Add the protobuf codec.", settings=Settings(workspace_level="shell"))
COPY = "/state/checkouts/w1/copy-1"
PROTOC = "FROM wolfi-base\nRUN apk add protoc\n"
NEW_HABITAT = "sha256:habitat-protoc"
NEW_SLICE = "sha256:slice-protoc"


async def end_at_once(duration: timedelta) -> None:
    """A sleep ending at once, so a coder's held ``needs_habitat`` call ends and its run pauses
    for a rerun rather than being answered within the run."""


class SettingUpTree(FakeTree):
    """A coder's tree whose ``prepare`` runs its setup through its tree's setup runner, as
    ``CheckoutCoderTree.prepare`` does, raising :class:`TreeFailed` when it fails."""

    async def prepare(self, keep: bool) -> str:
        path = await super().prepare(keep)
        if self.setup is not None and self.setup_runners is not None:
            failure = await self.setup_runners.tree(self.setup, path)
            if failure is not None:
                raise TreeFailed(f"Setting up the coder's tree failed: {failure}")
        return path


@dataclass
class Rig:
    session: WorkspaceHost
    runtime: FakeBuildRuntime
    steps: PlacedSteps
    replies: list[str] = field(default_factory=list)

    def setup_images(self) -> list[str]:
        started = dict(self.runtime.started)
        return [
            started[run.place.container_id].image
            for run in self.steps.runs
            if run.name == "setup" and run.root == FakeTree.path
        ]


def asks() -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("needs_habitat", needs=["protoc"], reason="It compiles .proto files.")
        return "completed"

    return script


def proposes(rig: list[Rig], checkouts: WrittenCheckouts) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        rig[0].runtime.habitat_id, rig[0].runtime.slice_id = NEW_HABITAT, NEW_SLICE
        checkouts.copy_changes[COPY] = {"Dockerfile": PROTOC}
        await call("propose_habitat", dockerfile_path="Dockerfile", notes="Adds protoc.")
        return "completed"

    return script


def completes(rig: list[Rig]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        rig[0].replies.append("ran")
        await call("complete_task", summary="Add the codec")
        return "completed"

    return script


async def test_a_coders_rerun_for_a_kept_recipe_sets_up_its_tree_on_the_recipes_image() -> None:
    made: list[Rig] = []
    tree = SettingUpTree()
    tree.tracked[tree.base] = list(TRACKED)
    tree.setup = SETUP
    tree.files[tree.base, "Dockerfile"] = "FROM wolfi-base\n"
    checkouts, runtime, steps = WrittenCheckouts(), FakeBuildRuntime(), PlacedSteps()
    session, _, _ = opening(
        runtime,
        steps,
        tree=tree,
        scripts=(asks(), proposes(made, checkouts), completes(made)),
        checkouts=checkouts,
        habitats=LISTED,
        sleep=end_at_once,
    )
    made.append(Rig(session, runtime, steps))
    await built(session)
    await send(session, AddTask(task=CODEC))
    await send(session, RunTasks())
    await eventually(lambda: [t.status for t in builder_tasks(session)] == ["completed"])
    await eventually(lambda: session._board.get("1").status not in UNSETTLED_STATUSES)
    await session.close()

    assert made[0].replies == ["ran"]
    assert made[0].setup_images()[-1:] == [NEW_SLICE]
