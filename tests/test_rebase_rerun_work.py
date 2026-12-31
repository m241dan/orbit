from collections.abc import Mapping, Sequence

from orbit.agent.application.ports import Replay, Restore, SetAside
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.merge_holds import BlockingTask, FindingFix, Hold
from orbit.agent.domain.pair_integration import LANDING_REBASING
from orbit.agent.domain.recipes import RecipeImage, name_recipe, read_recipe
from orbit.protocol import BUGS_REVIEWER, AddTask, RunTasks, TurnEndReason
from tests.agent_fakes import (
    Call,
    FakeStore,
    FakeTree,
    Script,
    claims_done,
    counted_on,
    gives_up,
    send,
)
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import builder_tasks, built, opening
from tests.merge_hold_helpers import NO_REVIEW, STRESS, parts_of
from tests.pair_pods import PairedMail
from tests.recipe_hosts import BASE_FILES, CODEC, COPY, LISTED, NEW_HABITAT, NEW_SLICE, PROTOC
from tests.recipe_trees import CommittingTree
from tests.waiting import eventually


class StackingTree(CommittingTree):
    """A :class:`CommittingTree` keeping the commits on its branch, oldest first, in
    :attr:`present`, whose ``set_aside`` takes those after its start up to its end off, as git's
    would, each call's in :attr:`taken`, and whose ``replay_aside`` and ``restore_aside``, unless
    dropped or refused, put copies of those set aside after their start up to their end back on
    top, each copy's original in :attr:`origins`."""

    def __init__(self, checkouts: FakeCheckouts, files: Mapping[str, str]) -> None:
        super().__init__(checkouts, files)
        self.present: list[str] = []
        self.made: list[str] = []
        self.aside: list[str] = []
        self.taken: dict[tuple[str, str], list[str]] = {}
        self.origins: dict[str, str] = {}

    async def commit(self, message: str) -> bool:
        made = await super().commit(message)
        head = await self.head()
        self.present.append(head)
        self.made.append(head)
        self.origins[head] = head
        return made

    async def set_aside(self, start: str, end: str) -> SetAside:
        aside = await super().set_aside(start, end)
        taken = _span(self.present, start, end)
        self.aside += taken
        self.taken[start, end] = taken
        self.present = [commit for commit in self.present if commit not in taken]
        return aside

    async def replay_aside(self, start: str, end: str) -> Replay:
        replay = await super().replay_aside(start, end)
        if replay == "replayed":
            await self._put_back(start, end)
        return replay

    async def restore_aside(self, start: str, end: str) -> Restore:
        restore = await super().restore_aside(start, end)
        if restore != "refused":
            await self._put_back(start, end)
        return restore

    async def _put_back(self, start: str, end: str) -> None:
        for commit in [each for each in _span(self.made, start, end) if each in self.aside]:
            self.aside.remove(commit)
            self.agent_commits += 1
            copy = await self.head()
            self._hold(copy, self.read_at(commit))
            self.present.append(copy)
            self.made.append(copy)
            self.origins[copy] = self.origins[commit]

    def holds(self, origin: str) -> bool:
        return origin in {self.origins[commit] for commit in self.present}

    def keeps_aside(self, origin: str) -> bool:
        return origin in {self.origins[commit] for commit in self.aside}

    def has_taken(self, origin: str, start: str, end: str) -> bool:
        return origin in {self.origins[commit] for commit in self.taken.get((start, end), [])}


def _span(commits: Sequence[str], start: str, end: str) -> list[str]:
    first = commits.index(start) + 1 if start in commits else 0
    last = commits.index(end) + 1 if end in commits else len(commits)
    return list(commits[first:last])


HELD_BY_STRESS = Hold("stress", "base", "Stress tests", "2 stress tests failed", 1)
FIX_THE_CRASH = BlockingTask(BUGS_REVIEWER, "1a2b3c4d", "Fix the crash", None)
MOVED_DOCKERFILE = "FROM wolfi-base:2\n"
REBASED = f"{MOVED_DOCKERFILE}RUN apk add protoc\n"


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


def moves_the_base_and_lands(tree: StackingTree) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
        await call("complete_task", summary="Fix the crash")
        return "completed"

    return script


def listed_host(
    store: FakeStore, tree: StackingTree, runtime: FakeBuildRuntime, *scripts: Script
) -> WorkspaceHost:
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
    return host


async def held_with_proven_recipe(
    store: FakeStore, tree: StackingTree, runtime: FakeBuildRuntime, *scripts: Script
) -> WorkspaceHost:
    """A host whose merges a stress hold holds, with a task whose work, carrying the recipe
    proven for it, waits to merge, its agent and then others playing ``scripts``."""
    store.holds = (HELD_BY_STRESS,)
    tree.checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    host = listed_host(store, tree, runtime, *scripts)
    await built(host)
    await counted_on(host)
    await eventually(lambda: parts_of(host)[1].held)
    await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())
    await eventually(lambda: host._work.waiting_to_merge == ("1",))
    return host


async def parked_with_proven_recipe(
    store: FakeStore, tree: StackingTree, runtime: FakeBuildRuntime, *scripts: Script
) -> WorkspaceHost:
    """A host whose task, paired, has its work, carrying the recipe proven for it, parked for
    its pair, its agent and then others playing ``scripts``."""
    tree.checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    host = listed_host(store, tree, runtime, *scripts)
    await built(host)
    await counted_on(host)
    host._work._desk.pairs = PairedMail({"1"}, host._board.find)
    await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())
    await eventually(lambda: host._work.is_parked("1"))
    await eventually(lambda: not host._turns.running)
    return host


async def test_a_holds_fix_over_held_work_whose_base_recipe_moved_reruns_it_with_its_commits() -> (
    None
):
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = StackingTree(checkouts, BASE_FILES)
    scripts = (
        claims_done,
        moves_the_base_and_lands(tree),
        rebases(runtime, checkouts),
        claims_done,
    )
    host = await held_with_proven_recipe(store, tree, runtime, *scripts)
    [original] = tree.present
    await parts_of(host)[1].hold_finding(FIX_THE_CRASH, FindingFix("2", "batch-1", "queued"))

    await send(host, AddTask(task=CODEC))
    await send(host, RunTasks())
    await eventually(lambda: host._board.get("2").merge == "merged")
    await eventually(lambda: [t.status for t in builder_tasks(host)] == ["completed"])
    await eventually(lambda: host._work.waiting_to_merge == ("1",))

    assert tree.holds(original)
    assert tree.restored_aside == [("base-moved", original)]
    assert host._work.waiting[0].count == 2
    await parts_of(host)[1].hear_proven_fix({"2"})
    parts_of(host)[0].run("stress", "nightly")
    await eventually(lambda: host._board.get("1").merge == "merged")
    assert tree.holds(original)
    assert tree.base == tree.present[-1]
    await host.close()


async def test_parked_work_rerun_for_its_rebase_parks_its_earlier_commits_with_its_own() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = StackingTree(checkouts, BASE_FILES)
    scripts = (claims_done, rebases(runtime, checkouts), claims_done)
    host = await parked_with_proven_recipe(store, tree, runtime, *scripts)
    [original] = tree.made
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})

    assert await host._work.land_parked("1") == LANDING_REBASING
    await eventually(lambda: host._board.get("1").status == "completed")
    await eventually(lambda: not host._turns.running)

    [parked] = host._work.parked
    assert tree.has_taken(original, parked.start, parked.tip)
    assert tree.present == []
    assert len(tree.set_asides) == 3
    await host.close()


async def test_parked_work_rerun_for_its_rebase_that_gives_up_is_parked_again_with_it() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = StackingTree(checkouts, BASE_FILES)
    scripts = (claims_done, rebases(runtime, checkouts), gives_up)
    host = await parked_with_proven_recipe(store, tree, runtime, *scripts)
    [original] = tree.made
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})

    assert await host._work.land_parked("1") == LANDING_REBASING
    await eventually(lambda: host._board.get("1").status == "gave_up")
    await eventually(lambda: not host._turns.running)

    assert tree.restored_aside != []
    assert host._work.is_parked("1")
    assert not tree.holds(original)
    assert tree.keeps_aside(original)
    [kept] = host._work.parked
    assert kept.ref != ""
    await host.close()


async def test_parked_work_that_cant_come_back_for_its_rebase_rerun_stays_parked() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = StackingTree(checkouts, BASE_FILES)
    scripts = (claims_done, rebases(runtime, checkouts), gives_up)
    host = await parked_with_proven_recipe(store, tree, runtime, *scripts)
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
    tree.restores.append("refused")

    assert await host._work.land_parked("1") == LANDING_REBASING
    [parked] = host._work.parked
    await eventually(lambda: host._board.get("1").status == "gave_up")
    await eventually(lambda: not host._turns.running)

    assert host._board.get("1").reason.endswith(f"it stays parked, kept on {parked.ref}.")
    assert host._work.parked == (parked,)
    await host.close()
