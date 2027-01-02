import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, Reply, StepRunner, TreeFailed
from orbit.agent.application.proof_runs import CheckoutRuns, ProofRuns
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.finding_verdicts import (
    NO_HABITAT_TO_RUN,
    OWN_FINDINGS_HEADING,
    RUN_CUT_SHORT,
)
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.proving import ProofRefused, SetupFailed, word_proof_unstarted
from orbit.agent.domain.reviews import LandingReview, ReviewLimits, pause_notice
from orbit.agent.domain.sessions import SessionRecord
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.usage_limits import RuntimeStop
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
    SUPER_LENS_REVIEWERS,
    SUPER_REVIEW,
    TESTS_REVIEWER,
    ActivateSession,
    Event,
    Notice,
    RunTasks,
    Snapshot,
    TaskChanged,
    TaskState,
    TaskStatus,
    TurnEndReason,
)
from orbit.tracing import AttributeKey, Span, SpanEventName
from orbit.wording import NO_STEPS_NOTE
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
    gives_up,
    lane_of,
    last_of,
    reports,
    send,
    session_for,
    settle,
    start,
)
from tests.habitat_fakes import FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR
from tests.session_builders import opened, store_with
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

    async def run_landed(self, commit: str, proofs: Sequence[Proof]) -> CheckoutRuns | ProofRefused:
        return ProofRefused(word_proof_unstarted(SetupFailed("npm ci failed")))


class GatedRuns(ProofRuns):
    """Proof runs held at :attr:`gate` once :attr:`entered` is set, until the gate opens."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.gate = asyncio.Event()

    async def run_landed(self, commit: str, proofs: Sequence[Proof]) -> CheckoutRuns | ProofRefused:
        self.entered.set()
        await self.gate.wait()
        return ProofRefused("Unreachable once cancelled.")


type LaneLanded = Callable[[TaskState, str, Span, tuple[str, ...], LandingReview], Awaitable[None]]


class LandingCalls:
    """Wraps a review lane's ``landed``, noting each call's task and the cancel it ended with."""

    def __init__(self, session: WorkspaceHost) -> None:
        self._landed = lane_of(session).landed
        self.tasks: list[asyncio.Task[Any]] = []
        self.cancelled: list[asyncio.CancelledError] = []

    async def __call__(
        self,
        state: TaskState,
        commit: str,
        span: Span,
        concerns: tuple[str, ...],
        reviewed: LandingReview,
    ) -> None:
        task = asyncio.current_task()
        assert task is not None
        self.tasks.append(task)
        try:
            await self._landed(state, commit, span, concerns, reviewed)
        except asyncio.CancelledError as cancelled:
            self.cancelled.append(cancelled)
            raise


class QuietLandingCalls(LandingCalls):
    """Lands as a review lane's ``landed`` does, but queues the batch review the fix task's landing
    makes due quietly, as a session settling what it restored does."""

    def __init__(self, session: WorkspaceHost) -> None:
        super().__init__(session)
        self._lane = lane_of(session)
        self._lane_landed: LaneLanded = self._landed
        self._landed = self._land_fix_quietly

    async def _land_fix_quietly(
        self,
        state: TaskState,
        commit: str,
        span: Span,
        concerns: tuple[str, ...],
        reviewed: LandingReview,
    ) -> None:
        if state.origin != "merge-pass":
            await self._lane_landed(state, commit, span, concerns, reviewed)
            return
        await self._lane._end_filed(state, "fixed", span)
        await self._lane._queue_quietly(self._lane.planner.landed(state, commit, concerns))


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
    ``merge_passes``, under the shipped triggers unless ``options`` names others."""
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
        review_limits=TWO_ROUNDS,
        tree=FakeTree(changes=("src/x.py",)),
        store=store,
        **{"triggers": SHIPPED_TRIGGERS, **options},
    )
    return session


def with_habitat(steps: StepRunner, checkouts: FakeCheckouts) -> dict[str, Any]:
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
    fresh = "/state/checkouts/unregistered/landed-c2"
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
    unrun = (
        SpanEventName.PROOF_UNRUN,
        {AttributeKey.PROOF_STEP: PROOF_STEP, AttributeKey.ERROR_MESSAGE: NO_HABITAT_TO_RUN},
    )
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


def super_review_on_fix() -> dict[str, Trigger]:
    shipped = SHIPPED_TRIGGERS[SUPER_REVIEW]
    on_fix = shipped.model_copy(update={"every": 1, "when": {"origin": ["merge-pass"]}})
    return {**SHIPPED_TRIGGERS, SUPER_REVIEW: on_fix}


def booked_roles(tasks: tuple[TaskState, ...], origin: str) -> list[str]:
    return sorted(state.task.role for state in tasks if state.origin == origin)


async def test_a_cancel_cutting_a_proof_recheck_short_still_books_the_super_review_it_fired() -> (
    None
):
    runs = GatedRuns()
    batch_lenses = [judges([], [], "F1")] * 3
    session = proof_session("logic", batch_lenses, triggers=super_review_on_fix())
    lane = lane_of(session)
    lane._hooks = replace(lane._hooks, proofs=runs)
    landings = LandingCalls(session)
    lane.landed = landings  # type: ignore[method-assign]
    await start(session)
    await asyncio.wait_for(runs.entered.wait(), 10)

    landings.tasks[-1].cancel()
    await eventually(lambda: landings.cancelled)
    await session.close()

    tasks = board_of(session).tasks
    assert booked_roles(tasks, SUPER_REVIEW) == sorted(SUPER_LENS_REVIEWERS)
    batch = sorted(t.task.role for t in tasks if lane._list_batches().get(t.id) == "batch-2")
    assert batch == [BUGS_REVIEWER, LOGIC_REVIEWER, TESTS_REVIEWER]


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


HANG = ("Hang on huge input", "normal")
SECOND_PROOF_STEP = "Proof F2 of batch-1"
SECOND_PROOF = replace(PROOF, finding="F2", command=("uv", "run", "pytest", "-k", "huge"))
LANDED_CHECKOUT = "/state/checkouts/unregistered/landed-c2"


class NamedSteps:
    """Steps coming out as :attr:`outcomes` gives by name, passing otherwise; each is noted with
    the root it ran in."""

    def __init__(self, outcomes: dict[str, StepOutcome]) -> None:
        self.outcomes = outcomes
        self.runs: list[tuple[str, str]] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs.append((step.name, root))
        return self.outcomes.get(step.name, StepPassed("ok"))

    def runs_in(self, root: str) -> list[str]:
        return [name for name, ran_in in self.runs if ran_in == root]


def two_proof_session(
    batch_lenses: list[Script], merge_passes: tuple[Script, ...], **options: Any
) -> WorkspaceHost:
    """A session whose first task's commit review finds the crash and the hang by the Bugs lens,
    which one fix task files, both their proofs landed with it, and whose batch review plays
    ``batch_lenses`` and ``merge_passes``; its project has a setup."""
    found = ((CRASH, PROOF), (HANG, SECOND_PROOF))
    return landed_proofs_session(found, batch_lenses, merge_passes, **options)


def landed_proofs_session(
    found: tuple[tuple[tuple[str, str], Proof], ...],
    batch_lenses: list[Script],
    merge_passes: tuple[Script, ...],
    **options: Any,
) -> WorkspaceHost:
    """A session whose first task's commit review finds each of ``found``'s findings by the Bugs
    lens, which one fix task files, each with its proof landed with it, and whose batch review
    plays ``batch_lenses`` and ``merge_passes``; its project has a setup."""
    store = FakeStore()
    store.finding_proofs.update({number: proof for number, (_, proof) in enumerate(found, 1)})
    store.last_finding_proof_id = len(found)
    findings = tuple(finding for finding, _ in found)
    keys = [f"F{number}" for number in range(1, len(found) + 1)]
    tree = FakeTree(changes=("src/x.py",))
    tree.setup = Setup(command=("make", "deps"))
    session, _, _ = session_for(
        claims_done,
        *[reports(*findings) if role == BUGS_REVIEWER else reports() for role in LENS_REVIEWERS],
        claims_done,
        *batch_lenses,
        reviewers=(files("Fix them", keys, []), *merge_passes),
        review=True,
        triggers=SHIPPED_TRIGGERS,
        review_limits=TWO_ROUNDS,
        tree=tree,
        store=store,
        **options,
    )
    return session


async def test_a_batchs_landed_proofs_run_in_one_checkout_after_one_setup_however_each_ends() -> (
    None
):
    briefs: list[str] = []
    replies: list[Reply] = []
    merged: list[str] = []
    steps, checkouts = NamedSteps({PROOF_STEP: ASSERTED}), FakeCheckouts()
    session = two_proof_session(
        [judges(briefs, replies, "F2"), judges([], [])],
        (merges(merged),),
        **with_habitat(steps, checkouts),
    )
    tasks = await run_to_end(session)

    assert steps.runs_in(LANDED_CHECKOUT) == ["setup", PROOF_STEP, SECOND_PROOF_STEP]
    assert [made for made in checkouts.made if "/landed-" in made[0]] == [(LANDED_CHECKOUT, "c2")]
    assert LANDED_CHECKOUT in checkouts.dropped
    own = find_own_brief(briefs).split(OWN_FINDINGS_HEADING, 1)[1]
    assert "Run at c2 after the batch landed: passed." in own
    assert "Crash on empty input" not in own
    assert replies[0].text == "Recorded: F2 is verified."
    assert [(f.id, f.outcome, f.reason) for f in tasks[2].findings] == [
        ("F1", "reopened", FAILED_NOTE),
        ("F2", "verified", "It checks the length first."),
    ]
    [brief] = merged
    assert f"F1 · {BUGS_REVIEWER} · normal: Reopened: Crash on empty input" in brief


async def test_a_failed_setup_leaves_every_landed_proof_not_run_and_reopens_nothing() -> None:
    briefs: list[str] = []
    traced = Traced()
    steps = NamedSteps({"setup": StepFailed("no network", 1)})
    session = two_proof_session(
        [judges(briefs, [], "F1", "F2"), judges([], [])],
        (),
        telemetry=traced.telemetry,
        **with_habitat(steps, FakeCheckouts()),
    )
    tasks = await run_to_end(session)

    unstarted = word_proof_unstarted(SetupFailed("no network"))
    assert steps.runs_in(LANDED_CHECKOUT) == ["setup"]
    own = find_own_brief(briefs)
    assert own.count(f"Run at c2 after the batch landed: not run: {unstarted}") == 2
    assert [(f.id, f.outcome) for f in tasks[2].findings] == [
        ("F1", "verified"),
        ("F2", "verified"),
    ]
    events = span_events(traced)
    assert (
        SpanEventName.PROOF_UNRUN,
        {AttributeKey.PROOF_STEP: PROOF_STEP, AttributeKey.ERROR_MESSAGE: unstarted},
    ) in events
    assert (
        SpanEventName.PROOF_UNRUN,
        {AttributeKey.PROOF_STEP: SECOND_PROOF_STEP, AttributeKey.ERROR_MESSAGE: unstarted},
    ) in events


async def test_a_checkout_git_cant_make_leaves_every_landed_proof_not_run() -> None:
    briefs: list[str] = []
    steps = NamedSteps({})
    session = two_proof_session(
        [judges(briefs, [], "F1", "F2"), judges([], [])],
        (),
        **with_habitat(steps, UnmadeProofCheckouts()),
    )
    tasks = await run_to_end(session)

    unmade = "Git failed making its checkout: fatal: bad object c2"
    assert find_own_brief(briefs).count(f"Run at c2 after the batch landed: not run: {unmade}") == 2
    assert [name for name, _ in steps.runs if name.startswith("Proof ")] == []
    assert [(f.id, f.outcome) for f in tasks[2].findings] == [
        ("F1", "verified"),
        ("F2", "verified"),
    ]


LEAK = ("Leak on retry", "normal")
THIRD_PROOF_STEP = "Proof F3 of batch-1"
THIRD_PROOF = replace(PROOF, finding="F3", command=("uv", "run", "pytest", "-k", "retry"))


class GatedLandedRuns(ProofRuns):
    """Proof runs held at :attr:`gate` once :attr:`entered` is set, then run by ``runs``."""

    def __init__(self, runs: ProofRuns) -> None:
        self._runs = runs
        self.entered = asyncio.Event()
        self.gate = asyncio.Event()

    async def run_landed(self, commit: str, proofs: Sequence[Proof]) -> CheckoutRuns | ProofRefused:
        self.entered.set()
        await self.gate.wait()
        return await self._runs.run_landed(commit, proofs)


async def test_a_cancel_cuts_every_landed_proof_of_a_batch_short_and_reopens_nothing() -> None:
    briefs: list[str] = []
    traced = Traced()
    steps = NamedSteps({PROOF_STEP: ASSERTED})
    found = ((CRASH, PROOF), (HANG, SECOND_PROOF), (LEAK, THIRD_PROOF))
    session = landed_proofs_session(
        found,
        [judges(briefs, [], "F1", "F2", "F3"), judges([], [])],
        (),
        telemetry=traced.telemetry,
        **with_habitat(steps, FakeCheckouts()),
    )
    lane = lane_of(session)
    assert lane._hooks.proofs is not None
    runs = GatedLandedRuns(lane._hooks.proofs)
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
    ]
    await eventually(lambda: batch_tasks(board_of(session).tasks) == lenses)
    await session.close()

    assert steps.runs_in(LANDED_CHECKOUT) == []
    own = find_own_brief(briefs)
    assert own.count(f"Run at c2 after the batch landed: not run: {RUN_CUT_SHORT}") == 3
    assert [(f.id, f.outcome) for f in board_of(session).tasks[2].findings] == [
        ("F1", "verified"),
        ("F2", "verified"),
        ("F3", "verified"),
    ]
    unrun = [
        attributes for name, attributes in span_events(traced) if name == SpanEventName.PROOF_UNRUN
    ]
    assert unrun == [
        {AttributeKey.PROOF_STEP: PROOF_STEP, AttributeKey.ERROR_MESSAGE: RUN_CUT_SHORT},
        {AttributeKey.PROOF_STEP: SECOND_PROOF_STEP, AttributeKey.ERROR_MESSAGE: RUN_CUT_SHORT},
        {AttributeKey.PROOF_STEP: THIRD_PROOF_STEP, AttributeKey.ERROR_MESSAGE: RUN_CUT_SHORT},
    ]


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


def files_then_waits(landed: asyncio.Event) -> Script:
    async def merge(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("suggest_task", title="Fix the crash", prompt="Fix it.", findings=["F1"])
        await landed.wait()
        await call("complete_task", summary="1 task from 1 finding")
        return "completed"

    return merge


def is_landed_in_filling_batch(store: FakeStore) -> bool:
    reviews = store.saved[-1].reviews if store.saved else None
    batch = None if reviews is None else reviews.planner.batches.get("batch-1")
    return batch is not None and batch.filling and bool(batch.landed)


def filing_session(store: FakeStore, *batch_lenses: Script, **options: Any) -> WorkspaceHost:
    """A session whose first task's commit review finds the crash by the logic lens and whose
    batch review plays ``batch_lenses``; ``options`` give it its merge passes."""
    session, _, _ = session_for(
        claims_done,
        *lenses_finding("logic"),
        claims_done,
        *batch_lenses,
        review=True,
        triggers=SHIPPED_TRIGGERS,
        review_limits=TWO_ROUNDS,
        tree=FakeTree(changes=("src/x.py",)),
        store=store,
        **options,
    )
    return session


async def land_the_fix_mid_merge(session: WorkspaceHost, store: FakeStore) -> None:
    await start(session)
    await eventually(lambda: len(board_of(session).tasks) == 9)
    await send(session, RunTasks())
    await eventually(lambda: is_landed_in_filling_batch(store))


async def crash_after_the_fix_lands() -> SessionRecord:
    """The record a session saves once the fix task lands while the merge pass that filed it still
    runs, as a crash would leave it."""
    store = FakeStore()
    session = filing_session(store, reviewers=(files_then_waits(asyncio.Event()),))
    await land_the_fix_mid_merge(session, store)
    record = store.saved[-1]
    await session.close()
    return record


def changed_tasks(events: list[Event]) -> set[str]:
    return {event.task.id for event in events if isinstance(event, TaskChanged)}


async def test_a_failing_proof_rechecked_by_a_batch_review_queued_on_recovery_reopens_quietly() -> (
    None
):
    record = await crash_after_the_fix_lands()
    store = store_with(record)
    store.finding_proofs[1] = PROOF
    store.last_finding_proof_id = 1
    merged: list[str] = []
    steps, checkouts = ProofSteps(ASSERTED), FakeCheckouts()
    session, _, _ = session_for(
        judges([], []),
        judges([], []),
        reviewers=(merges(merged),),
        review=True,
        triggers=SHIPPED_TRIGGERS,
        review_limits=TWO_ROUNDS,
        tree=FakeTree(changes=("src/x.py",)),
        store=store,
        new_id=lambda: "session-2",
        **with_habitat(steps, checkouts),
    )
    events = await opened(session, ActivateSession(session="session-1"))
    snapshot = last_of(Snapshot, events)
    await send(session, RunTasks())
    tasks = board(await asyncio.wait_for(settle(session), 10))
    await session.close()

    assert steps.proof_runs == [(PROOF.command, LANDED_CHECKOUT)]
    assert (LANDED_CHECKOUT, "c2") in checkouts.made
    reopened = [("F1", "reopened", FAILED_NOTE)]
    assert [(f.id, f.outcome, f.reason) for f in snapshot.tasks[4].findings] == reopened
    assert snapshot.tasks[4].id not in changed_tasks(events)
    assert LOGIC_REVIEWER not in [role for role, _, _ in tasks_after_fix(tasks)]
    [brief] = merged
    assert f"F1 · {LOGIC_REVIEWER} · normal: Reopened: Crash on empty input" in brief


async def test_a_failing_proof_rechecked_by_a_batch_review_on_landing_publishes_its_reopening() -> (
    None
):
    merged: list[str] = []
    session = proof_session(
        "logic",
        [judges([], []), judges([], [])],
        (merges(merged),),
        **with_habitat(ProofSteps(ASSERTED), FakeCheckouts()),
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    lens_task = board(events)[4].id
    published = [
        [(f.id, f.outcome, f.reason) for f in event.task.findings]
        for event in events
        if isinstance(event, TaskChanged) and event.task.id == lens_task
    ]
    assert [("F1", "reopened", FAILED_NOTE)] in published
    [brief] = merged
    assert f"F1 · {LOGIC_REVIEWER} · normal: Reopened: Crash on empty input" in brief


async def test_a_proof_failing_as_a_merge_pass_ends_after_its_fix_keeps_its_finding_reopened() -> (
    None
):
    store = FakeStore()
    store.finding_proofs[1] = PROOF
    store.last_finding_proof_id = 1
    landed = asyncio.Event()
    merged: list[str] = []
    session = filing_session(
        store,
        judges([], []),
        judges([], []),
        reviewers=(files_then_waits(landed), merges(merged)),
        **with_habitat(ProofSteps(ASSERTED), FakeCheckouts()),
    )
    await land_the_fix_mid_merge(session, store)
    landed.set()
    tasks = board(await asyncio.wait_for(settle(session), 10))
    await session.close()

    reopened = [("F1", "reopened", FAILED_NOTE)]
    assert [(f.id, f.outcome, f.reason) for f in tasks[4].findings] == reopened
    assert len(merged) == 1


class EndingCalls:
    """Wraps a review lane's ``ended``, noting each call's task and the cancel it ended with."""

    def __init__(self, session: WorkspaceHost) -> None:
        self._ended = lane_of(session).ended
        self.tasks: list[asyncio.Task[Any]] = []
        self.cancelled: list[asyncio.CancelledError] = []

    async def __call__(self, state: TaskState, stop: RuntimeStop | None = None) -> None:
        task = asyncio.current_task()
        assert task is not None
        self.tasks.append(task)
        try:
            await self._ended(state, stop)
        except asyncio.CancelledError as cancelled:
            self.cancelled.append(cancelled)
            raise


async def files_two(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("suggest_task", title="Fix the crash", prompt="Fix it.", findings=["F1"])
    await call("suggest_task", title="Fix the hang", prompt="Fix it.", findings=["F2"])
    await call("complete_task", summary="2 tasks from 2 findings")
    return "completed"


def gives_up_once(landed: asyncio.Event) -> Script:
    async def give_up(call: Call) -> TurnEndReason:
        await call("get_task")
        await landed.wait()
        await call("give_up", reason="blocked")
        return "completed"

    return give_up


class SignallingLandingCalls(LandingCalls):
    """Lands as a review lane's ``landed`` does, setting ``landed`` once a landing is done."""

    def __init__(self, session: WorkspaceHost, landed: asyncio.Event) -> None:
        super().__init__(session)
        self.landed = landed

    async def __call__(
        self,
        state: TaskState,
        commit: str,
        span: Span,
        concerns: tuple[str, ...],
        reviewed: LandingReview,
    ) -> None:
        await super().__call__(state, commit, span, concerns, reviewed)
        self.landed.set()


async def test_a_cancel_cutting_short_a_proof_recheck_due_as_a_fix_gives_up_books_the_review() -> (
    None
):
    briefs: list[str] = []
    runs = GatedRuns()
    landed = asyncio.Event()
    store = FakeStore()
    store.finding_proofs[1] = PROOF
    store.last_finding_proof_id = 1
    session, _, _ = session_for(
        claims_done,
        *[reports(CRASH, HANG) if role == BUGS_REVIEWER else reports() for role in LENS_REVIEWERS],
        claims_done,
        gives_up_once(landed),
        *[judges(briefs, [], "F1")] * 2,
        reviewers=(files_two,),
        review=True,
        triggers=SHIPPED_TRIGGERS,
        review_limits=TWO_ROUNDS,
        tree=FakeTree(changes=("src/x.py",)),
        store=store,
    )
    lane = lane_of(session)
    lane._hooks = replace(lane._hooks, proofs=runs)
    lane.landed = SignallingLandingCalls(session, landed)  # type: ignore[method-assign]
    endings = EndingCalls(session)
    lane.ended = endings  # type: ignore[method-assign]
    await start(session)
    await asyncio.wait_for(runs.entered.wait(), 10)

    endings.tasks[-1].cancel()
    await eventually(lambda: endings.cancelled)
    lenses = [
        (BUGS_REVIEWER, "bugs-review", "completed"),
        (TESTS_REVIEWER, "tests-review", "completed"),
    ]
    await eventually(lambda: batch_tasks(board_of(session).tasks)[1:] == lenses)
    await session.close()

    assert f"Run at c2 after the batch landed: not run: {RUN_CUT_SHORT}" in find_own_brief(briefs)
    assert [(f.id, f.outcome) for f in board_of(session).tasks[2].findings] == [
        ("F1", "verified"),
        ("F2", "given_up"),
    ]


BLANK = ("Crash on a blank line", "normal")
LAST_PROOF_STEP = "Proof F1 of batch-2"
LAST_CHECKOUT = "/state/checkouts/unregistered/landed-c3"
LAST_PROOF = replace(PROOF, batch="batch-2")
LAST_FAILED_NOTE = (
    "Its proof fails at c3 after the fix landed: E   assert parse('') == []\n1 failed."
)


def reports_and_judges(found: tuple[str, str], *verdicts: str) -> Script:
    async def judge(call: Call) -> TurnEndReason:
        await call("get_task")
        title, severity = found
        await call("report_finding", title=title, body="Why.", severity=severity, kind="other")
        for finding in verdicts:
            note = "It checks the length first."
            await call("verify_finding", id=finding, verdict="resolved", note=note)
        await call("complete_task", summary="Judged")
        return "completed"

    return judge


async def files_blank_and_hang(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("suggest_task", title="Fix the blank line", prompt="Fix it.", findings=["F1"])
    await call("suggest_task", title="Fix the hang", prompt="Fix it.", findings=["F2"])
    await call("complete_task", summary="2 tasks from 2 findings")
    return "completed"


def last_round_proof_session(
    steps: StepRunner, last_check: list[Script], merge_passes: tuple[Script, ...] = ()
) -> WorkspaceHost:
    """With two rounds: a commit review finds bugs's crash, whose fix's batch review finds bugs's
    blank line as F1, its proof landed with its fix, and tests's hang as F2, whose fix gives up;
    their batch, of round 2, plays ``last_check`` and ``merge_passes``, its proofs run by
    ``steps``."""
    store = FakeStore()
    store.finding_proofs[1] = LAST_PROOF
    store.last_finding_proof_id = 1
    session, _, _ = session_for(
        claims_done,
        *lenses_finding("bugs"),
        claims_done,
        reports_and_judges(BLANK, "F1"),
        reports(HANG),
        claims_done,
        gives_up,
        *last_check,
        reviewers=(files("Fix the crash", ["F1"], []), files_blank_and_hang, *merge_passes),
        review=True,
        triggers=SHIPPED_TRIGGERS,
        review_limits=TWO_ROUNDS,
        tree=FakeTree(changes=("src/x.py",)),
        store=store,
        **with_habitat(steps, FakeCheckouts()),
    )
    return session


def notices(events: list[Event]) -> list[str]:
    return [e.message for e in events if isinstance(e, Notice) and e.message != NO_STEPS_NOTE]


async def run_for_events(session: WorkspaceHost) -> list[Event]:
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()
    return events


async def test_a_proof_failing_at_the_last_round_reopens_its_finding_and_queues_no_lens() -> None:
    merged: list[str] = []
    steps = NamedSteps({LAST_PROOF_STEP: ASSERTED})
    session = last_round_proof_session(steps, [], (merges(merged),))
    events = await run_for_events(session)
    tasks = board(events)

    assert steps.runs_in(LAST_CHECKOUT) == [LAST_PROOF_STEP]
    assert [(t.task.role, t.origin, t.status) for t in tasks[14:]] == [
        (REVIEWER, "merge-pass", "completed"),
    ]
    assert [(f.id, f.outcome, f.reason) for f in tasks[9].findings] == [
        ("F1", "reopened", LAST_FAILED_NOTE)
    ]
    [brief] = merged
    assert f"F1 · {BUGS_REVIEWER} · normal: Reopened: Crash on a blank line" in brief
    assert f"{LAST_FAILED_NOTE}\n\nWhy." in brief
    assert notices(events) == [pause_notice(2)]
    assert lane_of(session).status.paused


async def test_a_proof_passing_at_the_last_round_is_shown_to_the_raising_lens_alone() -> None:
    briefs: list[str] = []
    replies: list[Reply] = []
    steps = NamedSteps({LAST_PROOF_STEP: StepPassed("1 passed")})
    session = last_round_proof_session(steps, [judges(briefs, replies, "F1")])
    events = await run_for_events(session)
    tasks = board(events)

    assert steps.runs_in(LAST_CHECKOUT) == [LAST_PROOF_STEP]
    assert [(t.task.role, t.origin, t.status) for t in tasks[14:]] == [
        (BUGS_REVIEWER, "bugs-review", "completed"),
    ]
    [brief] = briefs
    own = brief.split(OWN_FINDINGS_HEADING, 1)[1]
    assert "F1 · normal · other: Crash on a blank line" in own
    assert "Run at c3 after the batch landed: passed." in own
    assert replies[0].text == "Recorded: F1 is verified."
    assert [(f.id, f.outcome) for f in tasks[9].findings] == [("F1", "verified")]
    assert notices(events) == [pause_notice(2)]
    assert lane_of(session).status.paused
