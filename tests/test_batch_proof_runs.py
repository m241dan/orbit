import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from typing import Any

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, Reply, TreeFailed
from orbit.agent.application.proof_runs import CheckoutRuns, ProofRuns
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.finding_verdicts import (
    NO_HABITAT_TO_RUN,
    OWN_FINDINGS_HEADING,
    RUN_CUT_SHORT,
)
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.proving import ProofRefused, SetupFailed, word_proof_unstarted
from orbit.agent.domain.reviews import ReviewLimits
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import (
    StepFailed,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.protocol import (
    BUGS_REVIEWER,
    LENS_REVIEWERS,
    LOGIC_REVIEWER,
    REVIEWER,
    TESTS_REVIEWER,
    TaskState,
    TaskStatus,
    TurnEndReason,
)
from orbit.tracing import Span, SpanEventName
from tests.agent_fakes import (
    REVIEW,
    REVIEW_TRIGGER,
    SHIPPED_TRIGGERS,
    Call,
    FakeStore,
    FakeTree,
    Script,
    board,
    board_of,
    checking,
    claims_done,
    files,
    lane_of,
    reports,
    session_for,
    settle,
    start,
)
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

TWO_ROUNDS = ReviewLimits(rounds=2, slots=1)
CRASH = ("Crash on empty input", "normal")
TEST_FILE = "spec/bug-regression/test_parse.py"
PROOF_STEP = "Proof F1 of batch-1"
ASSERTED = StepFailed("E   assert parse('') == []\n1 failed", 1)
FAILED_NOTE = "Its proof fails at c2 after the fix landed: E   assert parse('') == []\n1 failed."

PROOF = Proof(
    session_id="session-1",
    batch="batch-1",
    finding="F1",
    commit="1a2b3c4d5e",
    kind="test",
    files={TEST_FILE: "def test_parse():\n    assert parse('') == []\n"},
    command=("uv", "run", "pytest", TEST_FILE),
    place=None,
    note="It fails on main.",
    output="1 failed",
    at=datetime(2026, 12, 27, 9, 0, tzinfo=UTC),
    state="landed",
)


class ProofSteps:
    """Steps passing, but for the landed proof's run, which comes out as :attr:`outcome`; each of
    its runs is noted with the root it ran in."""

    def __init__(self, outcome: StepOutcome) -> None:
        self.outcome = outcome
        self.proof_runs: list[tuple[tuple[str, ...], str]] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step.name != PROOF_STEP:
            return StepPassed("ok")
        self.proof_runs.append((step.command, root))
        return self.outcome


class UnmadeProofCheckouts(FakeCheckouts):
    """Checkouts git fails making for a landed proof's run, and makes for every other."""

    async def make(self, workspace_id: str, commit: str, name: str) -> str:
        if name.startswith("landed-"):
            raise TreeFailed(f"fatal: bad object {commit}")
        return await super().make(workspace_id, commit, name)


class SetupFailingRuns(ProofRuns):
    """Proof runs whose project's setup fails in every fresh checkout."""

    def __init__(self) -> None:
        pass

    async def run_landed(self, commit: str, proof: Proof) -> CheckoutRuns | ProofRefused:
        return ProofRefused(word_proof_unstarted(SetupFailed("npm ci failed")))


class GatedRuns(ProofRuns):
    """Proof runs held at :attr:`gate` once :attr:`entered` is set, until the gate opens."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.gate = asyncio.Event()

    async def run_landed(self, commit: str, proof: Proof) -> CheckoutRuns | ProofRefused:
        self.entered.set()
        await self.gate.wait()
        return ProofRefused("Unreachable once cancelled.")


type LaneLanded = Callable[[TaskState, str, Span], Awaitable[None]]


class LandingCalls:
    """Wraps a review lane's ``landed``, noting each call's task and the cancel it ended with."""

    def __init__(self, session: WorkspaceHost) -> None:
        self._landed = lane_of(session).landed
        self.tasks: list[asyncio.Task[Any]] = []
        self.cancelled: list[asyncio.CancelledError] = []

    async def __call__(self, state: TaskState, commit: str, span: Span) -> None:
        task = asyncio.current_task()
        assert task is not None
        self.tasks.append(task)
        try:
            await self._landed(state, commit, span)
        except asyncio.CancelledError as cancelled:
            self.cancelled.append(cancelled)
            raise


class QuietLandingCalls(LandingCalls):
    """Lands as a review lane's ``landed`` does, but queues the batch review the fix task's landing
    makes due quietly, as a session settling what it restored does."""

    def __init__(self, session: WorkspaceHost) -> None:
        super().__init__(session)
        self._landed = partial(land_fix_quietly, lane_of(session), self._landed)


async def land_fix_quietly(
    lane: ReviewLane, landed: LaneLanded, state: TaskState, commit: str, span: Span
) -> None:
    if state.origin != "merge-pass":
        await landed(state, commit, span)
        return
    await lane._end_filed(state, "fixed", span)
    await lane._queue_quietly(lane.planner.landed(state, commit))


def find_own_brief(briefs: list[str]) -> str:
    return next(brief for brief in briefs if OWN_FINDINGS_HEADING in brief)


def span_events(traced: Traced) -> list[tuple[str, dict[str, Any]]]:
    traced.close()
    return [
        (event.name, dict(event.attributes or {}))
        for span in traced.exporter.get_finished_spans()
        for event in span.events
    ]


def judges(briefs: list[str], replies: list[Reply], *verdicts: str) -> Script:
    async def judge(call: Call) -> TurnEndReason:
        briefs.append((await call("get_task")).text)
        for finding in verdicts:
            note = "It checks the length first."
            replies.append(await call("verify_finding", id=finding, verdict="resolved", note=note))
        await call("complete_task", summary="Judged")
        return "completed"

    return judge


def merges(briefs: list[str]) -> Script:
    async def merge(call: Call) -> TurnEndReason:
        briefs.append((await call("get_task")).text)
        await call("dismiss_finding", finding="F1", reason="Out of scope.")
        await call("complete_task", summary="Merged")
        return "completed"

    return merge


def lenses_finding(lens: str) -> list[Script]:
    return [
        reports(CRASH) if role == lens else reports()
        for role in (role.removesuffix("-reviewer") for role in LENS_REVIEWERS)
    ]


def proof_session(
    lens: str,
    batch_lenses: list[Script],
    merge_passes: tuple[Script, ...] = (),
    proof: Proof = PROOF,
    **options: Any,
) -> WorkspaceHost:
    """A session whose first task's commit review finds the crash by ``lens``, which one fix task
    files, its proof landed with it, and whose batch review plays ``batch_lenses`` and
    ``merge_passes``."""
    store = FakeStore()
    store.finding_proofs[1] = proof
    store.last_finding_proof_id = 1
    session, _, _ = session_for(
        claims_done,
        *lenses_finding(lens),
        claims_done,
        *batch_lenses,
        reviewers=(files("Fix the crash", ["F1"], []), *merge_passes),
        review=True,
        triggers=SHIPPED_TRIGGERS,
        review_limits=TWO_ROUNDS,
        tree=FakeTree(changes=("src/x.py",)),
        store=store,
        **options,
    )
    return session


def with_habitat(steps: ProofSteps, checkouts: FakeCheckouts) -> dict[str, Any]:
    return {
        "verification": checking((), steps),
        "habitat_checkouts": HabitatCheckouts(checkouts, LOCAL_MIRROR),
    }


async def run_to_end(session: WorkspaceHost) -> tuple[TaskState, ...]:
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()
    return board(events)


def batch_tasks(tasks: tuple[TaskState, ...]) -> list[tuple[str, str, TaskStatus]]:
    return [(t.task.role, t.origin, t.status) for t in tasks[9:]]


async def test_a_proof_passing_at_the_batchs_last_commit_is_shown_passing_to_its_queued_lens() -> (
    None
):
    briefs: list[str] = []
    replies: list[Reply] = []
    steps, checkouts = ProofSteps(StepPassed("1 passed")), FakeCheckouts()
    session = proof_session(
        "bugs", [judges(briefs, replies, "F1"), judges([], [])], **with_habitat(steps, checkouts)
    )
    tasks = await run_to_end(session)

    assert batch_tasks(tasks) == [
        (BUGS_REVIEWER, "bugs-review", "completed"),
        (TESTS_REVIEWER, "tests-review", "completed"),
    ]
    own = briefs[0].split(OWN_FINDINGS_HEADING, 1)[1]
    assert "Last run: passed as its fix landed.\nRun at c2 after the batch landed: passed." in own
    assert replies[0].text == "Recorded: F1 is verified."
    fresh = "/state/checkouts/unregistered/landed-batch-1-F1"
    assert steps.proof_runs == [(PROOF.command, fresh)]
    assert (fresh, "c2") in checkouts.made
    assert fresh in checkouts.dropped


async def test_a_failing_proof_reopens_its_finding_for_the_merge_pass_and_skips_its_lens() -> None:
    briefs: list[str] = []
    merged: list[str] = []
    steps = ProofSteps(ASSERTED)
    session = proof_session(
        "logic",
        [judges(briefs, []), judges(briefs, [])],
        (merges(merged),),
        **with_habitat(steps, FakeCheckouts()),
    )
    tasks = await run_to_end(session)

    assert batch_tasks(tasks) == [
        (BUGS_REVIEWER, "bugs-review", "completed"),
        (TESTS_REVIEWER, "tests-review", "completed"),
        (REVIEWER, "merge-pass", "completed"),
    ]
    assert LOGIC_REVIEWER not in [role for role, _, _ in batch_tasks(tasks)]
    note = FAILED_NOTE
    assert [(f.id, f.outcome, f.reason) for f in tasks[4].findings] == [("F1", "reopened", note)]
    assert all(OWN_FINDINGS_HEADING not in brief for brief in briefs)
    [brief] = merged
    assert f"F1 · {LOGIC_REVIEWER} · normal: Reopened: Crash on empty input" in brief
    assert f"{note}\n\nWhy." in brief
    assert [(f.id, f.outcome) for f in tasks[9].findings] == [("F1", "dismissed")]


async def test_a_proof_failing_again_leaves_its_finding_out_of_its_queued_lenss_briefing() -> None:
    briefs: list[str] = []
    merged: list[str] = []
    session = proof_session(
        "bugs",
        [judges(briefs, []), judges([], [])],
        (merges(merged),),
        **with_habitat(ProofSteps(ASSERTED), FakeCheckouts()),
    )
    tasks = await run_to_end(session)

    assert batch_tasks(tasks)[0] == (BUGS_REVIEWER, "bugs-review", "completed")
    assert OWN_FINDINGS_HEADING not in briefs[0]
    assert tasks[2].findings[0].outcome == "reopened"
    assert len(merged) == 1


async def test_a_proof_with_no_habitat_to_run_in_reopens_nothing_and_is_shown_not_run() -> None:
    briefs: list[str] = []
    traced = Traced()
    session = proof_session(
        "logic",
        [judges(briefs, [], "F1")] * 3,
        telemetry=traced.telemetry,
    )
    lane = lane_of(session)
    lane._hooks = replace(lane._hooks, proofs=None)
    tasks = await run_to_end(session)

    assert (LOGIC_REVIEWER, "logic-review", "completed") in batch_tasks(tasks)
    assert f"Run at c2 after the batch landed: not run: {NO_HABITAT_TO_RUN}" in find_own_brief(
        briefs
    )
    assert [(f.id, f.outcome) for f in tasks[4].findings] == [("F1", "verified")]
    unrun = (SpanEventName.PROOF_UNRUN, {"proof": PROOF_STEP, "error": NO_HABITAT_TO_RUN})
    assert unrun in span_events(traced)


async def test_a_proof_whose_container_wont_start_is_shown_not_run_with_the_reason() -> None:
    briefs: list[str] = []
    unstarted = ProofSteps(StepFailed("no space left on device"))
    session = proof_session(
        "logic",
        [judges(briefs, [], "F1")] * 3,
        **with_habitat(unstarted, FakeCheckouts()),
    )
    tasks = await run_to_end(session)

    assert "Run at c2 after the batch landed: not run: no space left on device" in find_own_brief(
        briefs
    )
    assert tasks[4].findings[0].outcome == "verified"


async def test_a_proof_whose_checkout_git_cant_make_is_shown_not_run() -> None:
    briefs: list[str] = []
    checkouts = UnmadeProofCheckouts()
    session = proof_session(
        "logic",
        [judges(briefs, [], "F1")] * 3,
        **with_habitat(ProofSteps(StepPassed("1 passed")), checkouts),
    )
    await run_to_end(session)

    assert (
        "Run at c2 after the batch landed: not run: Git failed making its checkout:"
        " fatal: bad object c2"
    ) in find_own_brief(briefs)


async def test_a_batch_with_no_landed_proofs_runs_none() -> None:
    steps = ProofSteps(ASSERTED)
    session = proof_session(
        "bugs",
        [judges([], [], "F1"), judges([], [])],
        proof=replace(PROOF, state="confirmed"),
        **with_habitat(steps, FakeCheckouts()),
    )
    tasks = await run_to_end(session)

    assert steps.proof_runs == []
    assert tasks[2].findings[0].outcome == "verified"


async def test_a_proof_with_no_habitat_image_to_run_from_is_shown_not_run() -> None:
    briefs: list[str] = []
    session = proof_session("logic", [judges(briefs, [], "F1")] * 3)
    tasks = await run_to_end(session)

    assert (
        "Run at c2 after the batch landed: not run: This test gave its host no way to run"
        " verification steps."
    ) in find_own_brief(briefs)
    assert tasks[4].findings[0].outcome == "verified"


async def test_a_proof_whose_projects_setup_fails_is_shown_not_run_with_the_reason() -> None:
    briefs: list[str] = []
    session = proof_session("logic", [judges(briefs, [], "F1")] * 3)
    lane = lane_of(session)
    lane._hooks = replace(lane._hooks, proofs=SetupFailingRuns())
    tasks = await run_to_end(session)

    unstarted = word_proof_unstarted(SetupFailed("npm ci failed"))
    assert f"Run at c2 after the batch landed: not run: {unstarted}" in find_own_brief(briefs)
    assert tasks[4].findings[0].outcome == "verified"


async def test_a_cancel_cutting_a_proof_recheck_short_still_books_the_batch_review() -> None:
    briefs: list[str] = []
    runs = GatedRuns()
    session = proof_session("logic", [judges(briefs, [], "F1")] * 3)
    lane = lane_of(session)
    lane._hooks = replace(lane._hooks, proofs=runs)
    landings = LandingCalls(session)
    lane.landed = landings  # type: ignore[method-assign]
    await start(session)
    await asyncio.wait_for(runs.entered.wait(), 10)

    landings.tasks[-1].cancel()
    await eventually(lambda: landings.cancelled)
    lenses = [
        (BUGS_REVIEWER, "bugs-review", "completed"),
        (TESTS_REVIEWER, "tests-review", "completed"),
        (LOGIC_REVIEWER, "logic-review", "completed"),
    ]
    await eventually(lambda: batch_tasks(board_of(session).tasks) == lenses)
    await session.close()

    assert f"Run at c2 after the batch landed: not run: {RUN_CUT_SHORT}" in find_own_brief(briefs)
    assert [(f.id, f.outcome) for f in board_of(session).tasks[4].findings] == [("F1", "verified")]


async def test_a_cancel_cutting_a_quiet_proof_recheck_short_still_books_the_batch_review() -> None:
    runs = GatedRuns()
    session = proof_session("logic", [judges([], [], "F1")] * 3)
    lane = lane_of(session)
    lane._hooks = replace(lane._hooks, proofs=runs)
    landings = QuietLandingCalls(session)
    lane.landed = landings  # type: ignore[method-assign]
    await start(session)
    await asyncio.wait_for(runs.entered.wait(), 10)

    landings.tasks[-1].cancel()
    await eventually(lambda: landings.cancelled)
    await session.close()

    booked = [
        (state.task.role, state.status)
        for state in board_of(session).tasks
        if lane._list_batches().get(state.id) == "batch-2"
    ]
    assert sorted(booked) == [
        (BUGS_REVIEWER, "pending"),
        (LOGIC_REVIEWER, "pending"),
        (TESTS_REVIEWER, "pending"),
    ]
    assert [f.outcome for f in board_of(session).tasks[4].findings] == ["fixed"]


ALWAYS_ON_LENSES = ("bugs-review", "tests-review")

WITHOUT_ALWAYS_ON_LENSES = {
    name: trigger.model_copy(update={"enabled": name not in ALWAYS_ON_LENSES})
    for name, trigger in SHIPPED_TRIGGERS.items()
}


def lenses_left_finding(lens: str, disabled: tuple[str, ...]) -> list[Script]:
    left = (role for role in LENS_REVIEWERS if role.removesuffix("-reviewer") not in disabled)
    return [reports(CRASH) if role == f"{lens}-reviewer" else reports() for role in left]


def logic_proof_session(
    triggers: dict[str, Trigger], reviewers: tuple[Script, ...]
) -> WorkspaceHost:
    """A session as :func:`proof_session` makes for the logic lens's crash, its proof failing at
    the batch's last commit, with ``triggers`` but for the always-on lenses, whose reviews run
    through ``reviewers`` after the fix is filed."""
    store = FakeStore()
    store.finding_proofs[1] = PROOF
    store.last_finding_proof_id = 1
    session, _, _ = session_for(
        claims_done,
        *lenses_left_finding("logic", ("bugs", "tests")),
        claims_done,
        reviewers=(files("Fix the crash", ["F1"], []), *reviewers),
        review=True,
        triggers={**triggers, **WITHOUT_ALWAYS_ON_LENSES},
        review_limits=TWO_ROUNDS,
        tree=FakeTree(changes=("src/x.py",)),
        store=store,
        **with_habitat(ProofSteps(ASSERTED), FakeCheckouts()),
    )
    return session


def tasks_after_fix(tasks: tuple[TaskState, ...]) -> list[tuple[str, str, TaskStatus]]:
    filing = next(index for index, state in enumerate(tasks) if state.origin == "merge-pass")
    return [(t.task.role, t.origin, t.status) for t in tasks[filing + 2 :]]


async def test_a_failing_proof_with_no_lens_booked_still_reaches_a_merge_pass() -> None:
    merged: list[str] = []
    session = logic_proof_session({}, (merges(merged),))
    tasks = await run_to_end(session)

    assert tasks_after_fix(tasks) == [(REVIEWER, "merge-pass", "completed")]
    [brief] = merged
    assert f"F1 · {LOGIC_REVIEWER} · normal: Reopened: Crash on empty input" in brief
    assert f"{FAILED_NOTE}\n\nWhy." in brief
    assert [(f.id, f.outcome) for f in tasks[2].findings] == [("F1", "reopened")]


async def test_a_failing_proof_whose_round_books_a_lone_non_lens_task_reaches_a_merge_pass() -> (
    None
):
    merged: list[str] = []
    batch_check = REVIEW_TRIGGER.model_copy(update={"when": {"review": "batch"}})
    session = logic_proof_session({REVIEW: batch_check}, (claims_done, merges(merged)))
    tasks = await run_to_end(session)

    assert tasks_after_fix(tasks) == [
        (REVIEWER, "review", "completed"),
        (REVIEWER, "merge-pass", "completed"),
    ]
    [brief] = merged
    assert f"F1 · {LOGIC_REVIEWER} · normal: Reopened: Crash on empty input" in brief
    assert [(f.id, f.title, f.outcome) for f in tasks[-2].findings] == [
        ("F1", "Reopened: Crash on empty input", "dismissed")
    ]


async def test_a_quiet_failing_proof_with_no_lens_booked_still_books_a_merge_pass() -> None:
    session = logic_proof_session({}, (merges([]),))
    lane = lane_of(session)
    lane.landed = QuietLandingCalls(session)  # type: ignore[method-assign]
    await start(session)
    await eventually(
        lambda: "batch-2" in lane._group_by_batch and lane._group_by_batch["batch-2"].merges
    )
    await session.close()

    group = lane._group_by_batch["batch-2"]
    assert [(f.title, f.outcome, f.reported_in) for f in group.findings] == [
        ("Reopened: Crash on empty input", "undecided", None)
    ]
    assert group.stage == "merging"
    assert [board_of(session).get(task_id).origin for task_id in group.merges] == ["merge-pass"]
