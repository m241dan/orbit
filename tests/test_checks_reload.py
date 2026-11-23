"""Reading the checks again as a landing changes the project's config: task checks a landing adds
verify the next task and run again at once, said; removed, the next task lands unverified, said;
a config that can't be read, or that changed outside the checks, leaves them as they were; a
landing that leaves the config alone doesn't read it; and work waiting under a hold on merges
that lands as it lifts reads them again as any landing does."""

import asyncio
from dataclasses import dataclass
from typing import Literal

from orbit.agent import Verification
from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.ports import ChecksUnreadable, TreeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.application.work_lane import Beside, WorkLane
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import (
    STEPS_REMOVED_NOTE,
    Setup,
    steps_changed_note,
    unchecked_note,
    unreadable_note,
)
from orbit.agent.domain.merge_holds import BlockingTask
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import (
    BUGS_REVIEWER,
    GIT_FAILED,
    INVALID,
    ErrorOccurred,
    Event,
    Notice,
    TaskSpec,
    VerificationSkipped,
)
from tests.agent_fakes import LINT, ROLES, STEP, FakeHalt, Steps, claims_done, desk_for
from tests.merge_hold_helpers import NO_REVIEW, LandingTree
from tests.reload_fakes import ScriptedChecks, config_tree, configured
from tests.waiting import eventually

TESTS = VerificationStep("Tests", ("pytest",))
CRASH = BlockingTask(BUGS_REVIEWER, "1a2b3c4d", "Fix the crash", None)


class Recording:
    """Publishing that keeps every event."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    async def __call__(self, event: Event) -> None:
        self.events.append(event)


@dataclass
class Reloading:
    """A work lane that reads its checks again with ``read`` as landings in ``tree`` change the
    config, verified by ``verifier``, publishing to ``seen``, with the ids of its two tasks,
    ``first`` and ``second``, how many times it ran the startup check again, ``rechecks``, and
    the ``holds`` on its merges, none on unless put on."""

    lane: WorkLane
    verifier: Verifier
    seen: Recording
    first: str
    second: str
    rechecks: list[None]
    holds: MergeHolds

    async def run(self) -> None:
        """Run both tasks to their end."""
        assert await asyncio.wait_for(self.lane.run(), 5) == "finished"

    async def release(self) -> None:
        """Lift the holds on merges by hand, and wait for the work waiting to land."""
        await self.holds.release()
        await eventually(lambda: not self.lane._releasing.running)

    def notices(self) -> list[str]:
        return [event.message for event in self.seen.events if isinstance(event, Notice)]

    def errors(self) -> list[ErrorOccurred]:
        return [event for event in self.seen.events if isinstance(event, ErrorOccurred)]


type Merges = Literal["unholdable", "holdable"]
"""Whether a lane's merges can be held: only those of a lane with holds can."""


def reloading(
    read: ScriptedChecks,
    verification: Verification,
    tree: LandingTree,
    merges: Merges = "unholdable",
) -> Reloading:
    """A work lane on two tasks, each claimed done, as :class:`Reloading` says, given its holds
    only if its ``merges`` are holdable."""
    seen = Recording()
    tasks = Tasks(TaskBoard(), seen)
    first = tasks.board.add(TaskSpec(prompt="Set up the checks."))
    second = tasks.board.add(TaskSpec(prompt="Add a flag."))
    desk = desk_for(seen, claims_done, claims_done, tree=tree, read_checks=read, triggers=NO_REVIEW)
    verifier = Verifier(verification, tasks, seen, tree)
    rechecks: list[None] = []

    async def recheck() -> None:
        rechecks.append(None)

    parts = HoldParts(
        tasks, lambda: ROLES, tree, Recording(), None, FakeHalt(), lambda role: None, unrun
    )
    holds = MergeHolds((), 3, parts)
    lane = WorkLane(
        desk,
        tasks,
        verifier,
        Beside(recheck=recheck, holds=holds if merges == "holdable" else None),
    )
    holds.released = lane.release
    return Reloading(lane, verifier, seen, first, second, rechecks, holds)


def unrun(name: str, trigger: str) -> None:
    """Run no set again: none holds merges here."""


async def test_task_checks_a_landing_adds_verify_the_next_task_and_run_again_at_once() -> None:
    steps = Steps(True, True)
    read = ScriptedChecks(configured(LINT, TESTS))
    lane = reloading(read, Verification((), steps), config_tree("base"))

    await lane.run()

    assert VerificationSkipped(task_id=lane.first, reason="no_steps") in lane.seen.events
    assert steps.runs == ["Lint", "Tests"]
    assert lane.notices() == [steps_changed_note((LINT, TESTS))]
    assert lane.notices() == ["Verification steps updated: `Lint`, `Tests`."]
    assert lane.rechecks == [None]
    assert read.roots == ["."]


async def test_a_landing_removing_every_task_check_lands_the_next_task_unverified() -> None:
    steps = Steps(True)
    lane = reloading(
        ScriptedChecks(configured()), Verification((STEP,), steps), config_tree("base")
    )

    await lane.run()

    assert steps.runs == ["Unit tests"]
    assert VerificationSkipped(task_id=lane.second, reason="no_steps") in lane.seen.events
    assert lane.notices() == [STEPS_REMOVED_NOTE]
    assert lane.rechecks == [None]


async def test_a_config_that_cannot_be_read_keeps_the_checks_and_says_why() -> None:
    steps = Steps(True, True)
    read = ScriptedChecks(ChecksUnreadable("config.toml: step 1 has no name"))
    lane = reloading(read, Verification((STEP,), steps), config_tree("base"))

    await lane.run()

    assert steps.runs == ["Unit tests", "Unit tests"]
    message = unreadable_note("config.toml: step 1 has no name")
    assert lane.errors() == [ErrorOccurred(code=INVALID, message=message)]
    assert message == (
        ".orbit/config.toml changed but couldn't be read: config.toml: step 1 has no name."
        " Still using the checks from before."
    )
    assert lane.notices() == []
    assert lane.rechecks == []


async def test_the_next_landing_that_reads_cleanly_applies() -> None:
    read = ScriptedChecks(ChecksUnreadable("bad"), configured(STEP, LINT))
    lane = reloading(read, Verification((STEP,), Steps(True, True)), config_tree("base", "c1"))

    await lane.run()

    assert lane.verifier.verification.steps == (STEP, LINT)
    assert lane.notices() == [steps_changed_note((STEP, LINT))]
    assert read.roots == [".", "."]


async def test_a_config_changed_outside_the_checks_changes_nothing_and_says_nothing() -> None:
    steps = Steps(True, True)
    read = ScriptedChecks(configured(STEP))
    lane = reloading(read, Verification((STEP,), steps), config_tree("base"))

    await lane.run()

    assert read.roots == ["."]
    assert steps.runs == ["Unit tests", "Unit tests"]
    assert lane.notices() == []
    assert lane.errors() == []
    assert lane.rechecks == []


async def test_a_new_setup_alone_is_used_without_a_word_or_a_recheck() -> None:
    setup = Setup(command=("uv", "sync"))
    tree = config_tree("base")
    lane = reloading(
        ScriptedChecks(configured(STEP, setup=setup)),
        Verification((STEP,), Steps(True, True)),
        tree,
    )

    await lane.run()

    assert tree.setup == setup
    assert lane.notices() == []
    assert lane.rechecks == []


async def test_a_landing_that_leaves_the_config_alone_does_not_read_it() -> None:
    read = ScriptedChecks()
    lane = reloading(read, Verification((STEP,), Steps(True, True)), config_tree())

    await lane.run()

    assert read.roots == []
    assert lane.notices() == []


async def test_when_git_cannot_tell_whether_the_config_changed_the_checks_stay_said() -> None:
    read = ScriptedChecks()
    tree = config_tree("base")
    tree.failures["changed_files"] = TreeFailed("git diff failed")
    lane = reloading(read, Verification((STEP,), Steps(True, True)), tree)

    await lane.run()

    assert read.roots == []
    message = unchecked_note("git diff failed")
    assert lane.errors() == [ErrorOccurred(code=GIT_FAILED, message=message)]
    assert lane.verifier.verification.steps == (STEP,)


async def held(lane: Reloading) -> None:
    """Run ``lane``'s tasks under a blocking finding's hold on merges, their work left waiting,
    then lift it by hand, landing that work."""
    await lane.holds.hold_finding(CRASH, "9", "batch-1")
    await lane.run()
    assert lane.lane.waiting_to_merge == (lane.first, lane.second)
    await lane.release()
    assert not lane.lane.waiting_to_merge


async def test_held_work_changing_the_task_checks_reloads_them_as_the_hold_lifts() -> None:
    read = ScriptedChecks(configured(LINT, TESTS))
    lane = reloading(read, Verification((), Steps()), config_tree("base"), "holdable")

    await held(lane)

    assert lane.verifier.verification.steps == (LINT, TESTS)
    assert lane.notices() == [steps_changed_note((LINT, TESTS))]
    assert lane.rechecks == [None]
    assert read.roots == ["."]


async def test_held_work_leaving_the_config_alone_does_not_read_it_as_the_hold_lifts() -> None:
    read = ScriptedChecks()
    lane = reloading(read, Verification((STEP,), Steps(True, True)), config_tree(), "holdable")

    await held(lane)

    assert read.roots == []
    assert lane.notices() == []


async def test_held_work_leaving_the_config_unreadable_keeps_the_checks_and_says_why() -> None:
    read = ScriptedChecks(ChecksUnreadable("config.toml: step 1 has no name"))
    lane = reloading(
        read, Verification((STEP,), Steps(True, True)), config_tree("base"), "holdable"
    )

    await held(lane)

    assert lane.verifier.verification.steps == (STEP,)
    message = unreadable_note("config.toml: step 1 has no name")
    assert lane.errors() == [ErrorOccurred(code=INVALID, message=message)]
    assert lane.notices() == []
    assert lane.rechecks == []
