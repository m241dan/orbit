import asyncio
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

import pytest

from orbit.agent.application.lanes import SessionGate
from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.ports import Merge, TreeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import (
    NO_CLAIM,
    Claim,
    TaskChecks,
    Verification,
    Verifier,
)
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.endings import gave_up
from orbit.agent.domain.habitat_waits import MissingTool
from orbit.agent.domain.pair_integration import (
    LANDING_CONFLICT,
    LANDING_GONE,
    LANDING_HALTED,
    LANDING_HELD,
    word_parked_work_kept,
)
from orbit.agent.domain.proofs import SPEC_FOLDER, SPEC_MARKER
from orbit.agent.domain.spec_folder import SPEC_FOLDER_STEP, TrackedFile, word_spec_refusal
from orbit.agent.domain.trees import Tree
from orbit.agent.domain.verification import FixTarget, Killed, StepFailure
from orbit.protocol import (
    PAIR_INTEGRATION,
    Event,
    MergeHold,
    TaskMerged,
    TaskSpec,
    TaskState,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROLES,
    STEP,
    Call,
    FakeHalt,
    FakeStore,
    Script,
    Steps,
    beside_for,
    checking,
    claims_done,
    desk_for,
    local_step_images,
)
from tests.habitat_fakes import PlacedSteps
from tests.history_tree import ROOT, HistoryTree
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import NO_REVIEW, STRESS
from tests.pair_pods import PairedMail
from tests.waiting import eventually


@dataclass
class Recording:
    events: list[Event] = field(default_factory=list)

    async def __call__(self, event: Event) -> None:
        self.events.append(event)


class Unmerging(HistoryTree):
    async def integrate(self) -> Merge:
        raise TreeFailed("git merge failed")


class Unchanging(HistoryTree):
    async def commit(self, message: str) -> bool:
        return False


@dataclass
class SpecHistory:
    """The trees verification writes and reads of ``history``, where the agent's uncommitted work
    changes ``work`` on its tip and a file's text names the commit that last changed it; its task
    check runs as ``steps`` say, and a chain gets one fallback fix."""

    history: HistoryTree
    steps: Steps
    work: tuple[str, ...] = ()

    @property
    def verification(self) -> Verification:
        return Verification(
            self.steps,
            self.write_tree,
            1,
            changed_paths=self.changed_paths,
            open_tree_files=lambda root: self,
        )

    async def write_tree(self, root: str) -> str:
        return self.history.write_work(self.work)

    async def changed_paths(self, root: str, before: str, after: str) -> list[str]:
        return await self.history.changed_files(before, after)

    async def find_tracked(self, commit: str, paths: Collection[str]) -> frozenset[str]:
        return frozenset(paths) & self.history.contents(commit)

    async def read_files(self, commit: str, paths: Sequence[str]) -> dict[str, str]:
        return {path: self.history.find_toucher(commit, path) for path in paths}

    async def read_blobs(self, commit: str, paths: Collection[str]) -> dict[str, str]:
        return await self.read_files(commit, sorted(await self.find_tracked(commit, paths)))

    async def read_tracked(self, commit: str, paths: Collection[str]) -> list[TrackedFile]:
        texts = await self.read_blobs(commit, paths)
        return [TrackedFile(path, "file", text.encode()) for path, text in texts.items()]

    async def list_tracked_under(self, commit: str, folders: Collection[str]) -> list[str]:
        files = self.history.contents(commit)
        return sorted(path for path in files if "/" in path and path.split("/")[0] in folders)

    async def is_ancestor(self, commit: str, descendant: str) -> bool:
        tip = self.history.tip if descendant == "HEAD" else descendant
        return commit in (ROOT, *self.history.ancestry(tip))

    def writes(self, *paths: str) -> Script:
        async def script(call: Call) -> TurnEndReason:
            self.work = paths
            return await claims_done(call)

        return script


class FixRecordingVerifier(Verifier):
    """Verifies as ``verification`` and ``checks`` say, nothing by default, keeping what each task
    was told it fixes under :attr:`fixings`."""

    def __init__(
        self,
        tasks: Tasks,
        seen: Recording,
        tree: HistoryTree,
        verification: Verification | None = None,
        checks: TaskChecks = lambda: (),
    ) -> None:
        verifying = verification or checking((), PlacedSteps()).verification
        super().__init__(verifying, checks, tasks, seen, tree)
        self.images = local_step_images()
        self.fixings: dict[str, FixTarget | None] = {}

    async def check(
        self,
        task_id: str,
        before: Tree,
        root: str,
        claim: Claim = NO_CLAIM,
        fixing: FixTarget | None = None,
    ) -> StepFailure | Killed | MissingTool | None:
        self.fixings[task_id] = fixing
        return await super().check(task_id, before, root, claim, fixing)


@dataclass
class Parking:
    """The lane is halted while ``halted`` is set."""

    lane: WorkLane
    tasks: Tasks
    task_ids: list[str]
    tree: HistoryTree
    mail: PairedMail
    seen: Recording
    halted: list[bool]
    verifier: FixRecordingVerifier

    @property
    def paired(self) -> str:
        return self.task_ids[0]

    async def run(self) -> None:
        assert await asyncio.wait_for(self.lane.run(), 5) == "finished"

    def merged(self) -> list[str]:
        merges = (event for event in self.seen.events if isinstance(event, TaskMerged))
        return [merge.task_id for merge in merges if merge.result == "merged"]


def parking(
    *changes: tuple[str, ...],
    tree: HistoryTree | None = None,
    held: bool = False,
    spec: SpecHistory | None = None,
    fixes: Sequence[Script] = (claims_done,),
) -> Parking:
    seen, halted = Recording(), [False]
    history = tree or HistoryTree(*changes)
    tasks = Tasks(TaskBoard(), seen)
    task_ids = [tasks.board.add(TaskSpec(prompt=f"Task {n}.")) for n in range(len(changes))]
    scripts = (*([claims_done] * len(changes)), *fixes)
    desk = desk_for(seen, *scripts, tree=history, triggers=NO_REVIEW)
    mail = PairedMail({task_ids[0]}, tasks.board.find)
    desk.pairs = mail
    verifier = (
        FixRecordingVerifier(tasks, seen, history)
        if spec is None
        else FixRecordingVerifier(tasks, seen, history, spec.verification, lambda: (STEP,))
    )
    parts = HoldParts(
        tasks, lambda: ROLES, history, seen, FakeStore(), FakeHalt(), kick_none, rerun
    )
    holds = MergeHolds((STRESS,) if held else (), 3, parts)
    gate = SessionGate(halted=lambda: halted[0])
    lane = WorkLane(desk, tasks, verifier, beside_for(desk, tasks, gate=gate, holds=holds))
    return Parking(lane, tasks, task_ids, history, mail, seen, halted, verifier)


def kick_none(role: str) -> None:
    """Run no lane: none starts by itself here."""


def rerun(name: str, trigger: str) -> None:
    """Run no set again: none fails here."""


async def test_a_paired_tasks_work_parks_off_the_tree_and_the_next_task_lands_alone() -> None:
    parked = parking(("src/api.py",), ("README.md",))

    await parked.run()

    assert parked.tree.set_asides == [(ROOT, "c1")]
    assert parked.lane.is_parked(parked.paired)
    assert parked.mail.parked == [parked.paired]
    assert parked.lane.parked_holds == (MergeHold(set="p1", commit="c1", reason=PAIR_INTEGRATION),)
    assert parked.merged() == [parked.task_ids[1]]
    assert parked.tree.contents(parked.tree.base) == {"README.md"}
    assert parked.tasks.board.get(parked.paired).status == "completed"


async def test_parked_work_lands_brought_back_onto_the_base_once_the_pair_says() -> None:
    parked = parking(("src/api.py",), ("README.md",))
    await parked.run()

    assert await parked.lane.land_parked(parked.paired) is None

    assert parked.tree.replayed_aside == [(ROOT, "c1")]
    assert parked.tree.contents(parked.tree.base) == {"README.md", "src/api.py"}
    assert parked.merged() == [parked.task_ids[1], parked.paired]
    assert not parked.lane.is_parked(parked.paired)
    assert parked.lane.parked_holds == ()
    assert parked.lane.find_parked_tip(parked.paired) is None


async def test_parked_work_moves_onto_a_base_that_moved_and_parks_there_again() -> None:
    parked = parking(("src/api.py",), ("README.md",))
    await parked.run()

    assert await parked.lane.rebase_parked(parked.paired) == "rebased"

    tip = parked.lane.find_parked_tip(parked.paired)
    assert tip is not None
    assert parked.tree.ancestry(tip) == ["c2", "c3"]
    assert parked.tree.tip == parked.tree.base == "c2"
    assert await parked.lane.rebase_parked(parked.paired) == "unmoved"


async def test_parked_work_conflicting_on_the_moved_base_stays_parked_as_it_was() -> None:
    parked = parking(("src/api.py",), ("README.md",))
    await parked.run()
    parked.tree.replays = ["dropped", "dropped"]

    assert await parked.lane.rebase_parked(parked.paired) == "conflict"
    assert await parked.lane.land_parked(parked.paired) == LANDING_CONFLICT

    assert parked.lane.find_parked_tip(parked.paired) == "c1"
    assert parked.merged() == [parked.task_ids[1]]


async def test_parked_work_that_doesnt_merge_parks_again_saying_why() -> None:
    parked = parking(("src/api.py",))
    await parked.run()
    parked.tree.merges = [Merge("blocked", "Your checkout has changes.")]

    reason = await parked.lane.land_parked(parked.paired)

    assert reason == "Your checkout has changes."
    assert parked.lane.is_parked(parked.paired)
    assert parked.tree.tip == parked.tree.base == ROOT
    assert parked.merged() == []


async def test_parked_work_doesnt_land_while_the_session_is_halted() -> None:
    parked = parking(("src/api.py",))
    await parked.run()
    parked.halted[0] = True

    assert await parked.lane.land_parked(parked.paired) == LANDING_HALTED
    assert parked.lane.is_parked(parked.paired)


async def test_parked_work_doesnt_land_while_merges_may_be_held() -> None:
    parked = parking(("src/api.py",), held=True)
    await parked.run()

    assert await parked.lane.land_parked(parked.paired) == LANDING_HELD
    assert parked.lane.is_parked(parked.paired)


async def test_releasing_the_lane_tells_the_pair_again_that_its_work_is_parked() -> None:
    parked = parking(("src/api.py",))
    await parked.run()

    parked.lane.release()

    await eventually(lambda: parked.mail.parked == [parked.paired, parked.paired])


async def test_releasing_the_lane_while_merges_may_be_held_tells_the_pair_nothing() -> None:
    parked = parking(("src/api.py",), held=True)
    await parked.run()

    parked.lane.release()

    assert await quiet_within(1.0)
    assert parked.mail.parked == [parked.paired]


async def test_releasing_the_lane_tells_a_pair_that_no_longer_works_nothing() -> None:
    parked = parking(("src/api.py",))
    await parked.run()
    parked.mail.paired.clear()

    parked.lane.release()

    assert await quiet_within(1.0)
    assert parked.mail.parked == [parked.paired]


async def test_a_fix_of_parked_work_brings_it_back_to_fix_and_parks_both_again() -> None:
    parked = parking(("src/api.py",), ("src/fix.py",))
    parked.tasks.board.remove(parked.task_ids[1])
    await parked.run()

    await parked.lane.queue_pair_fix(parked.paired, "Fix the integration.")
    [fix] = [state for state in parked.tasks.board.tasks if state.fixes == parked.paired]
    assert fix.task.prompt == "Fix the integration."
    await parked.run()

    assert parked.tasks.board.get(fix.id).status == "completed"
    assert parked.tree.restored_aside == [(ROOT, "c1")]
    assert parked.mail.parked == [parked.paired, parked.paired]
    tip = parked.lane.find_parked_tip(parked.paired)
    assert tip is not None
    assert len(parked.tree.ancestry(tip)) == 2
    assert parked.merged() == []


async def test_a_fix_of_parked_work_compares_from_the_commit_the_work_is_brought_back_onto() -> (
    None
):
    parked = parking(("src/api.py",), ("README.md",))
    await parked.run()
    landed = parked.tree.base
    await parked.lane.queue_pair_fix(parked.paired, "Fix the integration.")
    parked.tree.parents["moved"] = landed
    parked.tree.base = "moved"

    await parked.run()

    [fix] = [state for state in parked.tasks.board.tasks if state.fixes == parked.paired]
    assert landed != ROOT
    assert parked.tree.restored_aside == [(ROOT, "c1")]
    assert parked.verifier.fixings[fix.id] == FixTarget(None, landed)


SPEC_TEST = "spec/bug-regression/test_x.py"

SPEC_FILES = (f"{SPEC_FOLDER}/{SPEC_MARKER}", SPEC_TEST)


async def fix_parked_work_after_a_spec_landed(steps: Steps, *works: tuple[str, ...]) -> Parking:
    history = HistoryTree(("src/api.py",), SPEC_FILES)
    history.texts = {path: "[bug-regression]\n" for path in SPEC_FILES}
    spec = SpecHistory(history, steps)
    fixes = [spec.writes(*work) for work in works]
    parked = parking(("src/api.py",), SPEC_FILES, tree=history, spec=spec, fixes=fixes)
    await parked.run()
    await parked.lane.queue_pair_fix(parked.paired, "Fix the integration.")
    await parked.run()
    return parked


def find_fix_of(parked: Parking, task_id: str) -> TaskState:
    [fix] = [state for state in parked.tasks.board.tasks if state.fixes == task_id]
    return fix


async def test_a_fix_of_parked_work_keeping_a_spec_file_the_base_gained_reaches_its_checks() -> (
    None
):
    steps = Steps(True)
    parked = await fix_parked_work_after_a_spec_landed(steps, ("src/fix.py",))

    fix = find_fix_of(parked, parked.paired)
    assert parked.tree.contents(parked.tree.base) == set(SPEC_FILES)
    assert fix.status == "completed"
    assert steps.runs == [STEP.name]


async def test_a_fix_of_parked_work_editing_a_spec_file_is_refused() -> None:
    steps = Steps()
    parked = await fix_parked_work_after_a_spec_landed(steps, (SPEC_TEST,), (SPEC_TEST,))

    fix = find_fix_of(parked, parked.paired)
    assert fix.status == "unverified"
    assert fix.reason == f"{SPEC_FOLDER_STEP.name} failed"
    assert word_spec_refusal(SPEC_TEST) in fix.reason_detail
    assert steps.runs == []


async def test_parked_work_changing_a_spec_file_is_refused_and_set_aside_as_it_lands() -> None:
    marker = f"{SPEC_FOLDER}/{SPEC_MARKER}"
    history = HistoryTree((SPEC_TEST,))
    history.tracked = {ROOT: [marker]}
    history.files = {(ROOT, marker): "[bug-regression]\n"}
    history.texts = {SPEC_TEST: "def test_x():\n    pass\n"}
    parked = parking((SPEC_TEST,), tree=history)
    await parked.run()

    assert await parked.lane.land_parked(parked.paired) == word_spec_refusal(SPEC_TEST)

    assert parked.tree.base == ROOT
    assert parked.tree.tip == ROOT
    assert parked.merged() == []
    assert not parked.lane.is_parked(parked.paired)


async def test_a_fallback_fix_of_a_fix_of_parked_work_keeps_its_start_past_the_bases_spec() -> None:
    steps = Steps(False, False, True)
    parked = await fix_parked_work_after_a_spec_landed(steps, ("src/fix.py",), ("src/fix.py",))

    fix = find_fix_of(parked, parked.paired)
    fallback = find_fix_of(parked, fix.id)
    assert fallback.status == "completed"
    assert steps.runs == [STEP.name, STEP.name, STEP.name]
    assert parked.verifier.fixings[fallback.id] == FixTarget(STEP.name, parked.tree.base)


async def test_a_task_that_isnt_a_fix_is_told_of_no_fix() -> None:
    parked = parking(("src/api.py",))

    await parked.run()

    assert parked.verifier.fixings == {parked.paired: None}


async def test_a_fix_whose_parked_work_conflicts_on_the_tree_works_on_it_and_parks_again() -> None:
    parked = parking(("src/api.py",))
    await parked.run()
    await parked.lane.queue_pair_fix(parked.paired, "Fix the conflict.")
    parked.tree.restores = ["applied"]

    await parked.run()

    [fix] = [state for state in parked.tasks.board.tasks if state.fixes == parked.paired]
    assert parked.tasks.board.get(fix.id).status == "completed"
    assert parked.tree.restored_aside == [(ROOT, "c1")]
    assert parked.mail.parked == [parked.paired, parked.paired]
    assert parked.lane.find_parked_tip(parked.paired) not in (None, "c1")


async def test_a_fix_whose_parked_work_cant_come_back_gives_up_and_leaves_it_parked() -> None:
    parked = parking(("src/api.py",))
    await parked.run()
    await parked.lane.queue_pair_fix(parked.paired, "Fix the integration.")
    parked.tree.restores = ["refused"]

    await parked.run()

    [fix] = [state for state in parked.tasks.board.tasks if state.fixes == parked.paired]
    kept = word_parked_work_kept("refs/orbit/set-aside/c1")
    assert (fix.status, fix.reason) == ("gave_up", gave_up(kept)[0])
    assert "stash" not in kept
    assert parked.lane.is_parked(parked.paired)
    assert parked.lane.find_parked_tip(parked.paired) == "c1"
    assert parked.mail.parked == [parked.paired]


async def test_a_paired_task_that_committed_nothing_parks_no_commits_and_lands_none() -> None:
    parked = parking((), tree=Unchanging())
    await parked.run()

    assert parked.tree.set_asides == []
    assert await parked.lane.land_parked(parked.paired) is None
    assert parked.tree.replayed_aside == []
    assert not parked.lane.is_parked(parked.paired)


async def test_a_fix_of_parked_work_with_no_commits_brings_none_back_and_runs() -> None:
    parked = parking((), tree=Unchanging())
    await parked.run()
    await parked.lane.queue_pair_fix(parked.paired, "Fix the integration.")

    await parked.run()

    [fix] = [state for state in parked.tasks.board.tasks if state.fixes == parked.paired]
    assert parked.tasks.board.get(fix.id).status == "completed"
    assert parked.tree.restored_aside == []
    assert parked.mail.parked == [parked.paired, parked.paired]


async def test_parked_work_whose_tree_fails_to_prepare_stays_parked() -> None:
    parked = parking(("src/api.py",))
    await parked.run()
    parked.tree.failures["prepare"] = TreeFailed("the coder's tree is gone")

    with pytest.raises(TreeFailed):
        await parked.lane.land_parked(parked.paired)

    assert parked.lane.find_parked_tip(parked.paired) == "c1"
    assert parked.merged() == []


async def test_parked_work_whose_landing_fails_on_the_tree_stays_parked() -> None:
    parked = parking(("src/api.py",), tree=Unmerging(("src/api.py",)))
    await parked.run()

    with pytest.raises(TreeFailed):
        await parked.lane.land_parked(parked.paired)

    assert parked.lane.find_parked_tip(parked.paired) == "c1"


async def test_parked_work_forgotten_while_waiting_for_the_tree_neither_lands_nor_moves() -> None:
    parked = parking(("src/api.py",))
    await parked.run()
    parked.tree.base = "moved"

    async with parked.lane._tree_lock:
        landing = asyncio.create_task(parked.lane.land_parked(parked.paired))
        rebase = asyncio.create_task(parked.lane.rebase_parked(parked.paired))
        await asyncio.sleep(0)
        parked.lane.reset()

    assert await landing == LANDING_GONE
    assert await rebase == "unmoved"
    assert parked.tree.replayed_aside == []


async def test_parked_work_a_session_saved_is_parked_again_as_it_reopens() -> None:
    parked = parking(("src/api.py",), ("README.md",))
    await parked.run()
    saved = parked.lane.parked

    parked.lane.reset()
    assert not parked.lane.is_parked(parked.paired)
    parked.lane.reset(parked=saved)

    assert parked.lane.parked == saved
    assert parked.lane.find_parked_tip(parked.paired) == "c1"
    assert await parked.lane.land_parked(parked.paired) is None
    assert parked.merged() == [parked.task_ids[1], parked.paired]


async def test_parked_work_with_no_commits_lands_as_nothing_and_leaves_none_waiting() -> None:
    parked = parking((), tree=Unchanging())
    await parked.run()

    result = await parked.lane.land_parked(parked.paired)

    assert result is None
    assert not [event for event in parked.seen.events if isinstance(event, TaskMerged)]
    assert parked.tree.replayed_aside == []
    assert not parked.lane.is_parked(parked.paired)
    assert parked.lane.waiting == ()
