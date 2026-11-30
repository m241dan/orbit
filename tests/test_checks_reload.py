"""Reading the checks again as a landing changes the project's config: task checks a landing adds
verify the next task and run again at once, said; removed, the next task lands unverified, said;
a config that can't be read, or that changed outside the checks, leaves them as they were; a
landing that leaves the config alone doesn't read it; and work waiting under a hold on merges
that lands as it lifts reads them again as any landing does; each landing records on its task's
span whether the config changed, whether its checks were used and how many task checks it sets."""

import asyncio
from dataclasses import dataclass
from typing import Any, Literal

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode

from orbit.agent import Verification
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.ports import ChecksUnreadable, TreeFailed
from orbit.agent.application.task_trace import TaskTracing
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.application.work_lane import Beside, WorkLane
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import (
    STEPS_REMOVED_NOTE,
    Setup,
    word_steps_changed,
    word_unchecked,
    word_unreadable,
)
from orbit.agent.domain.merge_holds import BlockingTask
from orbit.agent.domain.verification import StepProgress, VerificationStep
from orbit.protocol import (
    BUGS_REVIEWER,
    GIT_FAILED,
    INVALID,
    ErrorOccurred,
    Event,
    Notice,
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
    Steps,
    checking,
    claims_done,
    desk_for,
)
from tests.merge_hold_helpers import NO_REVIEW, STRESS, LandingTree
from tests.reload_fakes import ScriptedChecks, config_tree, configured
from tests.telemetry_helpers import Traced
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
    ``first`` and ``second``, how many times it ran the startup check again, ``rechecks``, the
    ``holds`` on its merges, none on unless put on, and the ``desk`` whose agents' checks are
    those in use."""

    lane: WorkLane
    verifier: Verifier
    seen: Recording
    first: str
    second: str
    rechecks: list[None]
    holds: MergeHolds
    desk: AgentDesk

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
    verification: Checking,
    tree: LandingTree,
    merges: Merges = "unholdable",
    traced: Traced | None = None,
) -> Reloading:
    """A work lane on two tasks, each claimed done, as :class:`Reloading` says, given its holds
    only if its ``merges`` are holdable, its tasks traced to ``traced`` if given."""
    seen = Recording()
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
        Beside(
            recheck=recheck,
            holds=holds if merges == "holdable" else None,
            tracing=TaskTracing() if traced is None else TaskTracing(traced.telemetry),
        ),
    )
    holds.released = lane.release
    return Reloading(lane, verifier, seen, first, second, rechecks, holds, desk)


def unrun(name: str, trigger: str) -> None:
    """Run no set again: none holds merges here."""


async def test_task_checks_a_landing_adds_verify_the_next_task_and_run_again_at_once() -> None:
    steps = Steps(True, True)
    read = ScriptedChecks(configured(LINT, TESTS))
    lane = reloading(read, checking((), steps), config_tree("base"))

    await lane.run()

    assert VerificationSkipped(task_id=lane.first, reason="no_steps") in lane.seen.events
    assert steps.runs == ["Lint", "Tests"]
    assert lane.notices() == [word_steps_changed((LINT, TESTS))]
    assert lane.notices() == ["Verification steps updated: `Lint`, `Tests`."]
    assert lane.rechecks == [None]
    assert read.roots == ["."]


async def test_a_landing_removing_every_task_check_lands_the_next_task_unverified() -> None:
    steps = Steps(True)
    lane = reloading(ScriptedChecks(configured()), checking((STEP,), steps), config_tree("base"))

    await lane.run()

    assert steps.runs == ["Unit tests"]
    assert VerificationSkipped(task_id=lane.second, reason="no_steps") in lane.seen.events
    assert lane.notices() == [STEPS_REMOVED_NOTE]
    assert lane.rechecks == [None]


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
    assert lane.rechecks == []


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
    assert lane.rechecks == []


async def test_a_new_setup_alone_is_used_without_a_word_or_a_recheck() -> None:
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
    assert lane.rechecks == []


async def test_a_landing_that_leaves_the_config_alone_does_not_read_it() -> None:
    read = ScriptedChecks()
    lane = reloading(read, checking((STEP,), Steps(True, True)), config_tree())

    await lane.run()

    assert read.roots == []
    assert lane.notices() == []


async def test_when_git_cannot_tell_whether_the_config_changed_the_checks_stay_said() -> None:
    read = ScriptedChecks()
    tree = config_tree("base")
    tree.failures["changed_files"] = TreeFailed("git diff failed")
    lane = reloading(read, checking((STEP,), Steps(True, True)), tree)

    await lane.run()

    assert read.roots == []
    message = word_unchecked("git diff failed")
    assert lane.errors() == [ErrorOccurred(code=GIT_FAILED, message=message)]
    assert lane.verifier.task_checks == (STEP,)


def task_span(traced: Traced, task_id: str) -> ReadableSpan:
    """Task ``task_id``'s span."""
    [span] = [
        span
        for span in traced.spans("orbit.task")
        if span.attributes is not None and span.attributes["orbit.task.id"] == task_id
    ]
    return span


def checks_attributes(traced: Traced, task_id: str) -> dict[str, Any]:
    """The ``orbit.checks`` attributes of task ``task_id``'s span."""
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
    assert lane.rechecks == []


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
    tree = config_tree("base")
    tree.failures["changed_files"] = TreeFailed("git diff failed")
    lane = reloading(ScriptedChecks(), checking((STEP,), Steps(True, True)), tree, traced=traced)

    await lane.run()

    first = task_span(traced, lane.first)
    assert first.status.status_code == StatusCode.ERROR
    assert first.status.description == word_unchecked("git diff failed")
    [exception] = [event for event in first.events if event.name == "exception"]
    assert (exception.attributes or {})["exception.message"] == "git diff failed"
    assert checks_attributes(traced, lane.first) == {AttributeKey.CHECKS_CONFIG_CHANGED: False}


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
    lane = reloading(read, checking((), Steps()), config_tree("base"), "holdable")

    await held(lane)

    assert lane.verifier.task_checks == (LINT, TESTS)
    assert lane.notices() == [word_steps_changed((LINT, TESTS))]
    assert lane.rechecks == [None]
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
    assert lane.rechecks == []


async def test_checks_reloaded_mid_verification_leave_it_with_the_old_the_next_with_the_new() -> (
    None
):
    seen = Recording()
    tasks = Tasks(TaskBoard(), seen)
    first = tasks.board.add(TaskSpec(prompt="Set up the checks."))
    second = tasks.board.add(TaskSpec(prompt="Add a flag."))
    desk = desk_for(seen, task_checks=(STEP,))
    steps = Steps(True, True, True)
    steps.gate = asyncio.Event()
    verifier = Verifier(Verification(steps), lambda: desk.agents.checks.task_checks, tasks, seen)
    running = asyncio.create_task(verifier.check(first, None, "."))
    await eventually(lambda: steps.runs == [STEP.name])

    desk.use_checks(configured(LINT, TESTS))
    await verifier.use_steps()
    steps.gate.set()

    assert await asyncio.wait_for(running, 5) is None
    assert steps.runs == [STEP.name]
    assert verifier.progress == StepProgress((StepState(name=STEP.name, status="passed"),))
    assert await verifier.check(second, None, ".") is None
    assert steps.runs == [STEP.name, LINT.name, TESTS.name]
    assert verifier.progress.names == (LINT.name, TESTS.name)
