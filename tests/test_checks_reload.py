import asyncio
from dataclasses import dataclass
from typing import Any, Literal

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.ports import ChecksUnreadable, Merge, TreeFailed
from orbit.agent.application.spec_steps import SpecSteps
from orbit.agent.application.task_trace import TaskTracing
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import (
    CONFIG_PATH,
    STEPS_REMOVED_NOTE,
    Setup,
    word_checks_kept,
    word_steps_changed,
    word_unchecked,
    word_unreadable,
)
from orbit.agent.domain.merge_holds import BlockingTask, FindingFix
from orbit.agent.domain.skipped_settings import word_skipped
from orbit.agent.domain.trees import NotTaken
from orbit.agent.domain.verification import StepProgress, VerificationStep
from orbit.execution import ignore_change
from orbit.protocol import (
    BUGS_REVIEWER,
    GIT_FAILED,
    INVALID,
    ErrorOccurred,
    StepState,
    TaskSpec,
    VerificationSkipped,
)
from orbit.tracing import AttributeKey
from tests.agent_fakes import (
    LINT,
    ROLES,
    STEP,
    Checking,
    FakeHalt,
    FakeStore,
    Steps,
    beside_for,
    checking,
    claims_done,
    desk_for,
    find_no_work_start,
    local_step_images,
    read_notices,
    trace_as,
)
from tests.keeper_fakes import Published
from tests.merge_hold_helpers import NO_REVIEW, STRESS, LandingTree
from tests.reload_fakes import ScriptedChecks, config_tree, configured
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

TESTS = VerificationStep("Tests", ("pytest",))
CRASH = BlockingTask(BUGS_REVIEWER, "1a2b3c4d", "Fix the crash", None)


@dataclass
class Reloading:
    lane: WorkLane
    verifier: Verifier
    seen: Published
    first: str
    second: str
    holds: MergeHolds
    desk: AgentDesk

    async def run(self) -> None:
        assert await asyncio.wait_for(self.lane.run(), 5) == "finished"

    async def release(self) -> None:
        await self.holds.release()
        await eventually(lambda: not self.lane._releasing.running)

    def notices(self) -> list[str]:
        return read_notices(self.seen.events)

    def errors(self) -> list[ErrorOccurred]:
        return [event for event in self.seen.events if isinstance(event, ErrorOccurred)]


type Merges = Literal["unholdable", "holdable"]


def reloading(
    read: ScriptedChecks,
    verification: Checking,
    tree: LandingTree,
    merges: Merges = "unholdable",
    traced: Traced | None = None,
) -> Reloading:
    seen = Published()
    tasks = Tasks(TaskBoard(), seen)
    first = tasks.board.add(TaskSpec(prompt="Set up the checks."))
    second = tasks.board.add(TaskSpec(prompt="Add a flag."))
    desk = desk_for(
        seen,
        claims_done,
        claims_done,
        tree=tree,
        read_checks=read,
        task_checks=verification.task_checks,
        triggers=NO_REVIEW,
    )
    verifier = Verifier(
        verification.verification, lambda: desk.agents.checks.task_checks, tasks, seen, tree
    )
    verifier.images = local_step_images()
    parts = HoldParts(
        tasks,
        lambda: ROLES,
        tree,
        Published(),
        FakeStore(),
        FakeHalt(),
        ignore_change,
        ignore_change,
    )
    holds = MergeHolds((), 3, parts)
    lane = WorkLane(
        desk,
        tasks,
        verifier,
        beside_for(
            desk,
            tasks,
            holds=holds if merges == "holdable" else None,
            tracing=trace_as(TaskTracing, traced.telemetry if traced else None),
        ),
    )
    holds.released = lane.release
    return Reloading(lane, verifier, seen, first, second, holds, desk)


async def test_task_checks_a_landing_adds_verify_the_next_task() -> None:
    steps = Steps(True, True)
    read = ScriptedChecks(configured(LINT, TESTS))
    lane = reloading(read, checking((), steps), config_tree("base"))

    await lane.run()

    assert VerificationSkipped(task_id=lane.first, reason="no_steps") in lane.seen.events
    assert steps.runs == ["Lint", "Tests"]
    assert lane.notices() == [word_steps_changed((LINT, TESTS))]
    assert lane.notices() == ["Verification steps updated: `Lint`, `Tests`."]
    assert read.roots == ["."]


async def test_a_landing_removing_every_task_check_lands_the_next_task_unverified() -> None:
    steps = Steps(True)
    lane = reloading(ScriptedChecks(configured()), checking((STEP,), steps), config_tree("base"))

    await lane.run()

    assert steps.runs == ["Unit tests"]
    assert VerificationSkipped(task_id=lane.second, reason="no_steps") in lane.seen.events
    assert lane.notices() == [STEPS_REMOVED_NOTE]


async def test_a_config_that_cannot_be_read_keeps_the_checks_and_says_why() -> None:
    steps = Steps(True, True)
    read = ScriptedChecks(ChecksUnreadable("config.toml: step 1 has no name"))
    lane = reloading(read, checking((STEP,), steps), config_tree("base"))

    await lane.run()

    assert steps.runs == ["Unit tests", "Unit tests"]
    message = word_unreadable("config.toml: step 1 has no name")
    assert lane.errors() == [ErrorOccurred(code=INVALID, message=message)]
    assert message == (
        ".orbit/config.toml changed but couldn't be read: config.toml: step 1 has no name."
        " Still using the checks from before."
    )
    assert lane.notices() == []


async def test_the_next_landing_that_reads_cleanly_applies() -> None:
    read = ScriptedChecks(ChecksUnreadable("bad"), configured(STEP, LINT))
    lane = reloading(read, checking((STEP,), Steps(True, True)), config_tree("base", "c1"))

    await lane.run()

    assert lane.verifier.task_checks == (STEP, LINT)
    assert lane.desk.agents.checks == configured(STEP, LINT)
    assert lane.notices() == [word_steps_changed((STEP, LINT))]
    assert read.roots == [".", "."]


async def test_a_config_changed_outside_the_checks_changes_nothing_and_says_nothing() -> None:
    steps = Steps(True, True)
    read = ScriptedChecks(configured(STEP))
    lane = reloading(read, checking((STEP,), steps), config_tree("base"))

    await lane.run()

    assert read.roots == ["."]
    assert steps.runs == ["Unit tests", "Unit tests"]
    assert lane.notices() == []
    assert lane.errors() == []


async def test_a_new_setup_alone_is_used_without_a_word() -> None:
    setup = Setup(command=("uv", "sync"))
    tree = config_tree("base")
    lane = reloading(
        ScriptedChecks(configured(STEP, setup=setup)),
        checking((STEP,), Steps(True, True)),
        tree,
    )

    await lane.run()

    assert tree.setup == setup
    assert lane.notices() == []


async def test_a_landing_that_leaves_the_config_alone_does_not_read_it() -> None:
    read = ScriptedChecks()
    lane = reloading(read, checking((STEP,), Steps(True, True)), config_tree())

    await lane.run()

    assert read.roots == []
    assert lane.notices() == []


class DiffFailingOnceMerged(LandingTree):
    """A tree whose diff fails once, the first time it's asked after a merge."""

    def __init__(self) -> None:
        super().__init__()
        self.merged_once = False

    async def integrate(self) -> Merge:
        merge = await super().integrate()
        if not self.merged_once:
            self.failures["changed_files"] = TreeFailed("git diff failed")
        self.merged_once = True
        return merge


def diff_failing_config_tree() -> DiffFailingOnceMerged:
    tree = DiffFailingOnceMerged()
    tree.changed = {"base": [CONFIG_PATH]}
    return tree


async def test_when_git_cannot_tell_whether_the_config_changed_the_checks_stay_said() -> None:
    read = ScriptedChecks()
    tree = diff_failing_config_tree()
    lane = reloading(read, checking((STEP,), Steps(True, True)), tree)

    await lane.run()

    assert read.roots == []
    message = word_unchecked("git diff failed")
    assert lane.errors() == [ErrorOccurred(code=GIT_FAILED, message=message)]
    assert lane.verifier.task_checks == (STEP,)


def task_span(traced: Traced, task_id: str) -> ReadableSpan:
    [span] = [
        span
        for span in traced.spans("orbit.task")
        if span.attributes is not None and span.attributes["orbit.task.id"] == task_id
    ]
    return span


def checks_attributes(traced: Traced, task_id: str) -> dict[str, Any]:
    attributes = task_span(traced, task_id).attributes or {}
    return {name: value for name, value in attributes.items() if name.startswith("orbit.checks.")}


async def test_a_landing_adding_task_checks_records_them_reloaded_on_its_tasks_span() -> None:
    traced = Traced()
    read = ScriptedChecks(configured(LINT, TESTS))
    lane = reloading(read, checking((), Steps(True, True)), config_tree("base"), traced=traced)

    await lane.run()

    assert checks_attributes(traced, lane.first) == {
        AttributeKey.CHECKS_CONFIG_CHANGED: True,
        AttributeKey.CHECKS_RELOADED: True,
        AttributeKey.CHECKS_TASK_CHECKS: 2,
    }


async def test_a_config_that_cannot_be_read_records_it_changed_but_not_reloaded() -> None:
    traced = Traced()
    read = ScriptedChecks(ChecksUnreadable("config.toml: step 1 has no name"))
    lane = reloading(read, checking((STEP,), Steps(True, True)), config_tree("base"), traced=traced)

    await lane.run()

    assert checks_attributes(traced, lane.first) == {
        AttributeKey.CHECKS_CONFIG_CHANGED: True,
        AttributeKey.CHECKS_RELOADED: False,
    }


async def test_a_config_changed_outside_the_checks_records_it_changed_but_not_reloaded() -> None:
    traced = Traced()
    read = ScriptedChecks(configured(STEP))
    lane = reloading(read, checking((STEP,), Steps(True, True)), config_tree("base"), traced=traced)

    await lane.run()

    assert checks_attributes(traced, lane.first) == {
        AttributeKey.CHECKS_CONFIG_CHANGED: True,
        AttributeKey.CHECKS_RELOADED: False,
        AttributeKey.CHECKS_TASK_CHECKS: 1,
    }


async def test_a_reload_identical_to_the_checks_in_use_records_it_and_changes_nothing() -> None:
    traced = Traced()
    setup = Setup(command=("uv", "sync"))
    in_use = configured(STEP, sets=(STRESS,), setup=setup)
    tree = config_tree("base")
    lane = reloading(
        ScriptedChecks(configured(STEP, sets=(STRESS,), setup=setup)),
        checking((STEP,), Steps(True, True)),
        tree,
        traced=traced,
    )
    lane.desk.use_checks(in_use)

    await lane.run()

    assert checks_attributes(traced, lane.first) == {
        AttributeKey.CHECKS_CONFIG_CHANGED: True,
        AttributeKey.CHECKS_RELOADED: False,
        AttributeKey.CHECKS_TASK_CHECKS: 1,
    }
    assert lane.desk.agents.checks is in_use
    assert tree.setup is None
    assert lane.verifier.task_checks == (STEP,)
    assert lane.notices() == []


async def test_a_landing_that_leaves_the_config_alone_records_only_that_it_did() -> None:
    traced = Traced()
    lane = reloading(
        ScriptedChecks(), checking((STEP,), Steps(True, True)), config_tree(), traced=traced
    )

    await lane.run()

    assert checks_attributes(traced, lane.first) == {AttributeKey.CHECKS_CONFIG_CHANGED: False}
    assert checks_attributes(traced, lane.second) == {AttributeKey.CHECKS_CONFIG_CHANGED: False}


async def test_when_git_cannot_tell_the_tasks_span_records_the_error_and_no_change() -> None:
    traced = Traced()
    tree = diff_failing_config_tree()
    lane = reloading(ScriptedChecks(), checking((STEP,), Steps(True, True)), tree, traced=traced)

    await lane.run()

    first = task_span(traced, lane.first)
    assert first.status.status_code == StatusCode.ERROR
    assert first.status.description == word_unchecked("git diff failed")
    [exception] = [event for event in first.events if event.name == "exception"]
    assert (exception.attributes or {})["exception.message"] == "git diff failed"
    assert checks_attributes(traced, lane.first) == {AttributeKey.CHECKS_CONFIG_CHANGED: False}


async def held(lane: Reloading) -> None:
    await lane.holds.hold_finding(CRASH, FindingFix("9", "batch-1", "queued"))
    await lane.run()
    assert lane.lane.waiting_to_merge == (lane.first, lane.second)
    await lane.release()
    assert not lane.lane.waiting_to_merge


async def test_held_work_changing_the_task_checks_reloads_them_as_the_hold_lifts() -> None:
    read = ScriptedChecks(configured(LINT, TESTS))
    lane = reloading(read, checking((), Steps()), config_tree("base"), "holdable")

    await held(lane)

    assert lane.verifier.task_checks == (LINT, TESTS)
    assert lane.notices() == [word_steps_changed((LINT, TESTS))]
    assert read.roots == ["."]


async def test_held_work_leaving_the_config_alone_does_not_read_it_as_the_hold_lifts() -> None:
    read = ScriptedChecks()
    lane = reloading(read, checking((STEP,), Steps(True, True)), config_tree(), "holdable")

    await held(lane)

    assert read.roots == []
    assert lane.notices() == []


async def test_held_work_leaving_the_config_unreadable_keeps_the_checks_and_says_why() -> None:
    read = ScriptedChecks(ChecksUnreadable("config.toml: step 1 has no name"))
    lane = reloading(read, checking((STEP,), Steps(True, True)), config_tree("base"), "holdable")

    await held(lane)

    assert lane.verifier.task_checks == (STEP,)
    message = word_unreadable("config.toml: step 1 has no name")
    assert lane.errors() == [ErrorOccurred(code=INVALID, message=message)]
    assert lane.notices() == []


async def test_checks_reloaded_mid_verification_leave_it_with_the_old_the_next_with_the_new() -> (
    None
):
    seen = Published()
    tasks = Tasks(TaskBoard(), seen)
    first = tasks.board.add(TaskSpec(prompt="Set up the checks."))
    second = tasks.board.add(TaskSpec(prompt="Add a flag."))
    desk = desk_for(seen, task_checks=(STEP,))
    steps = Steps(True, True, True)
    steps.gate = asyncio.Event()
    verifier = Verifier(Verification(steps), lambda: desk.agents.checks.task_checks, tasks, seen)
    verifier.images = local_step_images()
    running = asyncio.create_task(verifier.check(first, NotTaken(), "."))
    await eventually(lambda: steps.runs == [STEP.name])

    desk.use_checks(configured(LINT, TESTS))
    await verifier.use_steps()
    steps.gate.set()

    assert await asyncio.wait_for(running, 5) is None
    assert steps.runs == [STEP.name]
    assert verifier.progress == StepProgress((StepState(name=STEP.name, status="passed"),))
    assert await verifier.check(second, NotTaken(), ".") is None
    assert steps.runs == [STEP.name, LINT.name, TESTS.name]
    assert verifier.progress.names == (LINT.name, TESTS.name)


SPEC_MARKER_PATH = "spec/orbit.toml"
SPEC_TESTS_MARKER = '[bug-regression]\ncommand = ["uv", "run", "pytest", "spec/bug-regression"]'


def marker_landing_tree(marker: str) -> LandingTree:
    tree = LandingTree()
    tree.changed = {"base": [SPEC_MARKER_PATH]}
    tree.tracked = {"base": [], "c1": [SPEC_MARKER_PATH]}
    tree.files["c1", SPEC_MARKER_PATH] = marker
    return tree


async def test_a_landing_that_adds_the_spec_marker_makes_the_next_task_run_its_steps() -> None:
    steps = Steps(True, True, True)
    tree = marker_landing_tree(SPEC_TESTS_MARKER)
    lane = reloading(ScriptedChecks(), checking((LINT,), steps), tree)
    lane.verifier.spec_steps = SpecSteps(tree, None, lane.seen, find_no_work_start)

    await lane.run()

    assert steps.runs == ["Lint", "Spec tests", "Lint"]


async def test_a_landing_that_adds_a_malformed_marker_notices_it_once_and_adds_no_step() -> None:
    steps = Steps(True, True)
    tree = marker_landing_tree("[bug-regression")
    lane = reloading(ScriptedChecks(), checking((LINT,), steps), tree)
    lane.verifier.spec_steps = SpecSteps(tree, None, lane.seen, find_no_work_start)

    await lane.run()

    assert steps.runs == ["Lint", "Lint"]
    unread = [notice for notice in lane.notices() if notice.startswith(SPEC_MARKER_PATH)]
    assert len(unread) == 1
    assert "can't be read" in unread[0]


async def test_a_marker_landed_where_git_cannot_diff_still_reaches_the_next_task() -> None:
    steps = Steps(True, True, True)
    tree = DiffFailingOnceMerged()
    tree.changed = {"base": [SPEC_MARKER_PATH]}
    tree.tracked = {"base": [], "c1": [SPEC_MARKER_PATH]}
    tree.files["c1", SPEC_MARKER_PATH] = SPEC_TESTS_MARKER
    lane = reloading(ScriptedChecks(), checking((LINT,), steps), tree)
    lane.verifier.spec_steps = SpecSteps(tree, None, lane.seen, find_no_work_start)

    await lane.run()

    assert steps.runs == ["Lint", "Spec tests", "Lint"]


class BaseMarkerTree(LandingTree):
    """A tree whose work changes only ``proof``, and whose merge also brings in the marker
    change the base branch took meanwhile, when ``marker_moved``."""

    def __init__(self, proof: str, marker_moved: bool) -> None:
        super().__init__()
        self.changed = {"base": [proof]}
        self._merged = [proof, SPEC_MARKER_PATH] if marker_moved else [proof]

    async def integrate(self) -> Merge:
        merge = await super().integrate()
        self.changed = {"base": self._merged}
        return merge


def malformed_landing_tree(after: str) -> LandingTree:
    proof = "spec/bug-regression/test_crash.py"
    before = "[bug-regression"
    tree = BaseMarkerTree(proof, after != before)
    tree.tracked = {commit: [SPEC_MARKER_PATH, proof] for commit in ("base", "c1")}
    tree.files["base", SPEC_MARKER_PATH] = before
    tree.files["c1", SPEC_MARKER_PATH] = after
    tree.files["base", proof] = tree.files["c1", proof] = "def test_crash() -> None: ..."
    return tree


def unread_notices(lane: Reloading) -> list[str]:
    return [notice for notice in lane.notices() if notice.startswith(SPEC_MARKER_PATH)]


async def test_a_landing_beside_an_unchanged_malformed_marker_notices_nothing_new() -> None:
    tree = malformed_landing_tree("[bug-regression")
    lane = reloading(ScriptedChecks(), checking((LINT,), Steps(True, True)), tree)
    lane.verifier.spec_steps = SpecSteps(tree, None, lane.seen, find_no_work_start)

    await lane.run()

    assert len(unread_notices(lane)) == 1


async def test_a_landing_changing_a_malformed_marker_to_another_notices_it_again() -> None:
    tree = malformed_landing_tree("[lint")
    lane = reloading(ScriptedChecks(), checking((LINT,), Steps(True, True, True)), tree)
    lane.verifier.spec_steps = SpecSteps(tree, None, lane.seen, find_no_work_start)

    await lane.run()

    assert len(unread_notices(lane)) == 2


COLOUR = word_skipped("colour")
MISSPELT = word_skipped("verificaton")


async def test_a_landing_adding_an_unknown_setting_beside_a_check_warns_of_it_once() -> None:
    steps = Steps(True, True, True)
    read = ScriptedChecks(configured(STEP, LINT, skipped=(COLOUR,)))
    lane = reloading(read, checking((STEP,), steps), config_tree("base"))

    await lane.run()

    assert steps.runs == ["Unit tests", "Unit tests", "Lint"]
    assert lane.notices() == [word_steps_changed((STEP, LINT)), COLOUR]
    assert lane.errors() == []


async def test_a_later_landing_keeping_the_same_unknown_setting_does_not_warn_again() -> None:
    read = ScriptedChecks(
        configured(STEP, LINT, skipped=(COLOUR,)), configured(STEP, skipped=(COLOUR,))
    )
    lane = reloading(read, checking((STEP,), Steps(True, True, True)), config_tree("base", "c1"))

    await lane.run()

    assert lane.desk.agents.checks == configured(STEP, skipped=(COLOUR,))
    assert lane.notices() == [
        word_steps_changed((STEP, LINT)),
        COLOUR,
        word_steps_changed((STEP,)),
    ]


async def test_a_misspelt_verification_table_keeps_the_task_checks_with_an_error() -> None:
    steps = Steps(True, True)
    read = ScriptedChecks(configured(skipped=(MISSPELT,)))
    lane = reloading(read, checking((STEP,), steps), config_tree("base"))

    await lane.run()

    assert steps.runs == ["Unit tests", "Unit tests"]
    assert lane.verifier.task_checks == (STEP,)
    message = word_checks_kept((MISSPELT,))
    assert lane.errors() == [ErrorOccurred(code=INVALID, message=message)]
    assert message == (
        ".orbit/config.toml changed and now has no task checks, but Orbit skipped what it"
        " doesn't know, so it's still using the checks from before:\n"
        ".orbit/config.toml: Orbit doesn't know verificaton, so it's skipped. Check the"
        " spelling, or update Orbit if a newer version added it."
    )
    assert lane.notices() == []


async def test_kept_checks_carry_the_skipped_warnings_of_the_config_that_kept_them() -> None:
    read = ScriptedChecks(configured(skipped=(MISSPELT,)))
    lane = reloading(read, checking((STEP,), Steps(True, True)), config_tree("base"))

    await lane.run()

    checks = lane.desk.agents.checks
    assert (checks.task_checks, checks.skipped) == ((STEP,), (MISSPELT,))


async def test_kept_checks_keep_a_warning_the_new_config_no_longer_has() -> None:
    read = ScriptedChecks(
        configured(STEP, LINT, skipped=(COLOUR,)), configured(skipped=(MISSPELT,))
    )
    lane = reloading(read, checking((STEP,), Steps(True, True, True)), config_tree("base", "c1"))

    await lane.run()

    assert lane.desk.agents.checks.skipped == (COLOUR, MISSPELT)


async def test_a_landing_fixing_what_kept_the_checks_clears_its_warning_quietly() -> None:
    read = ScriptedChecks(configured(skipped=(MISSPELT,)), configured(STEP))
    lane = reloading(read, checking((STEP,), Steps(True, True, True)), config_tree("base", "c1"))

    await lane.run()

    checks = lane.desk.agents.checks
    assert (checks.task_checks, checks.skipped) == ((STEP,), ())
    assert lane.notices() == []
    assert lane.errors() == [ErrorOccurred(code=INVALID, message=word_checks_kept((MISSPELT,)))]


async def test_kept_checks_record_them_not_reloaded_with_the_task_checks_still_used() -> None:
    traced = Traced()
    read = ScriptedChecks(configured(skipped=(MISSPELT,)))
    lane = reloading(read, checking((STEP,), Steps(True, True)), config_tree("base"), traced=traced)

    await lane.run()

    assert checks_attributes(traced, lane.first) == {
        AttributeKey.CHECKS_CONFIG_CHANGED: True,
        AttributeKey.CHECKS_RELOADED: False,
        AttributeKey.CHECKS_TASK_CHECKS: 1,
    }


async def test_with_no_task_checks_before_a_skipped_setting_is_taken_with_its_warning() -> None:
    read = ScriptedChecks(configured(skipped=(COLOUR,)))
    lane = reloading(read, checking((), Steps()), config_tree("base"))

    await lane.run()

    assert lane.desk.agents.checks == configured(skipped=(COLOUR,))
    assert lane.notices() == [COLOUR]
    assert lane.errors() == []
