from collections.abc import Mapping

from orbit.agent.application.ports import Replay, Restore, SetAside
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.pair_integration import LANDING_REBASING
from orbit.agent.domain.recipes import RecipeImage, name_recipe, read_recipe
from orbit.protocol import AddTask, RunTasks, TurnEndReason
from tests.agent_fakes import Call, FakeStore, FakeTree, Script, claims_done, counted_on, send
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import builder_tasks, built, opening
from tests.merge_hold_helpers import NO_REVIEW, STRESS
from tests.pair_pods import PairedMail
from tests.recipe_hosts import (
    BASE_FILES,
    CODEC,
    COPY,
    LISTED,
    NEW_HABITAT,
    NEW_SLICE,
    PROTOC,
)
from tests.recipe_trees import CommittingTree
from tests.waiting import eventually

MOVED_DOCKERFILE = "FROM wolfi-base:2\n"
REBASED = f"{MOVED_DOCKERFILE}RUN apk add protoc\n"


class StackTree(CommittingTree):
    """A :class:`CommittingTree` that keeps the work commits on its branch in :attr:`present`,
    takes them off under their range as git's ``set_aside`` would, and puts copies back as new
    commits on ``replay_aside`` and ``restore_aside``, each copy's first commit in
    :attr:`origins`."""

    def __init__(self, checkouts: FakeCheckouts, files: Mapping[str, str]) -> None:
        super().__init__(checkouts, files)
        self.present: list[str] = []
        self.asides: dict[tuple[str, str], list[str]] = {}
        self.origins: dict[str, str] = {}

    async def commit(self, message: str) -> bool:
        made = await super().commit(message)
        head = await self.head()
        self.present.append(head)
        self.origins[head] = head
        return made

    async def set_aside(self, start: str, end: str) -> SetAside:
        aside = await super().set_aside(start, end)
        cut = self.present.index(start) + 1 if start in self.present else 0
        self.asides[start, end] = self.present[cut:]
        self.present = self.present[:cut]
        return aside

    async def _put_back(self, start: str, end: str) -> None:
        for commit in self.asides.pop((start, end), []):
            self.agent_commits += 1
            copy = await self.head()
            self._hold(copy, self.read_at(commit))
            self.present.append(copy)
            self.origins[copy] = self.origins[commit]

    async def replay_aside(self, start: str, end: str) -> Replay:
        replay = await super().replay_aside(start, end)
        await self._put_back(start, end)
        return replay

    async def restore_aside(self, start: str, end: str) -> Restore:
        restore = await super().restore_aside(start, end)
        await self._put_back(start, end)
        return restore

    def is_kept(self, origin: str, start: str, tip: str) -> bool:
        held = [*self.present, *self.asides.get((start, tip), [])]
        return origin in {self.origins[commit] for commit in held}


def proven_for(session_id: str, task_id: str) -> RecipeImage:
    files: dict[str, str | None] = {"Dockerfile": PROTOC}
    return RecipeImage(
        name_recipe(read_recipe(files)),
        NEW_HABITAT,
        NEW_SLICE,
        (),
        None,
        session_id,
        task_id,
        files,
        name_recipe(read_recipe(dict(BASE_FILES))),
        "Dockerfile",
        None,
    )


def rebases(runtime: FakeBuildRuntime, checkouts: WrittenCheckouts) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        runtime.habitat_id, runtime.slice_id = NEW_HABITAT, NEW_SLICE
        checkouts.copy_changes[COPY] = {"Dockerfile": REBASED}
        await call("propose_habitat", dockerfile_path="Dockerfile", notes="Rebases protoc.")
        return "completed"

    return script


async def parked_host(
    store: FakeStore, tree: StackTree, runtime: FakeBuildRuntime, *scripts: Script
) -> WorkspaceHost:
    tree.checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    host, _, _ = opening(
        runtime,
        PlacedSteps(),
        tree=tree,
        store=store,
        checkouts=tree.checkouts,
        scripts=scripts,
        habitats=LISTED,
        sets=(STRESS,),
        triggers=NO_REVIEW,
    )
    await built(host)
    await counted_on(host)
    host._work._desk.pairs = PairedMail({"1"}, host._board.find)
    await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())
    await eventually(lambda: host._work.is_parked("1"))
    await eventually(lambda: not host._turns.running)
    return host


async def test_parked_work_rerun_after_a_recipe_rebase_keeps_its_original_commits() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = StackTree(checkouts, BASE_FILES)
    scripts = (claims_done, rebases(runtime, checkouts), claims_done)
    host = await parked_host(store, tree, runtime, *scripts)
    [original] = tree.origins
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})

    assert await host._work.land_parked("1") == LANDING_REBASING
    await eventually(lambda: [t.status for t in builder_tasks(host)] == ["completed"])
    await eventually(lambda: host._board.get("1").status == "completed")
    await eventually(lambda: host._work.is_parked("1"))
    await eventually(lambda: not host._turns.running)

    parked = host._work._parked_by_side["1"]
    assert tree.is_kept(original, parked.start, parked.tip)
    await host.close()
