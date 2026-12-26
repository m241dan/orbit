import asyncio
from dataclasses import dataclass, field

import pytest

from orbit.agent.application.lanes import SessionGate
from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.ports import Merge, TreeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import NO_CLAIM, Claim, Failure, Verifier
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
from orbit.agent.domain.trees import Tree
from orbit.agent.domain.verification import FixTarget, Killed
from orbit.protocol import PAIR_INTEGRATION, Event, MergeHold, TaskMerged, TaskSpec
from tests.agent_fakes import (
    ROLES,
    FakeHalt,
    FakeStore,
    beside_for,
    checking,
    claims_done,
    desk_for,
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


class FixRecordingVerifier(Verifier):
    """Verifies nothing, keeping what each task was told it fixes under :attr:`fixings`."""

    def __init__(self, tasks: Tasks, seen: Recording, tree: HistoryTree) -> None:
        super().__init__(checking((), PlacedSteps()).verification, lambda: (), tasks, seen, tree)
        self.fixings: dict[str, FixTarget | None] = {}

    async def check(
        self,
        task_id: str,
        before: Tree,
        root: str,
        claim: Claim = NO_CLAIM,
        fixing: FixTarget | None = None,
    ) -> Failure | Killed | MissingTool | None:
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
    *changes: tuple[str, ...], tree: HistoryTree | None = None, held: bool = False
) -> Parking:
    seen, halted = Recording(), [False]
    history = tree or HistoryTree(*changes)
    tasks = Tasks(TaskBoard(), seen)
    task_ids = [tasks.board.add(TaskSpec(prompt=f"Task {n}.")) for n in range(len(changes))]
    desk = desk_for(seen, *([claims_done] * (len(changes) + 1)), tree=history, triggers=NO_REVIEW)
    mail = PairedMail({task_ids[0]}, lambda task_id: tasks.board.get(task_id).fixes)
    desk.pairs = mail
    verifier = FixRecordingVerifier(tasks, seen, history)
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


async def test_a_fix_of_parked_work_compares_from_the_start_of_the_parked_work() -> None:
    parked = parking(("src/api.py",))
    await parked.run()
    await parked.lane.queue_pair_fix(parked.paired, "Fix the integration.")
    parked.tree.base = "moved"

    await parked.run()

    [fix] = [state for state in parked.tasks.board.tasks if state.fixes == parked.paired]
    assert parked.verifier.fixings[fix.id] == FixTarget(None, ROOT)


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
