import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, StartedContainer, TreeFailed
from orbit.agent.application.run_mounts import HandedFiles, RunMounts
from orbit.agent.application.workspace_host import UNREGISTERED_WORKSPACE, WorkspaceHost
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.endings import STOPPED_BY_YOU
from orbit.agent.domain.habitat_waits import HabitatWait
from orbit.agent.domain.merge_holds import FindingHold, word_finding_resumed
from orbit.agent.domain.proofs import ALREADY_FIXED, SPEC_MARKER, Proof
from orbit.agent.domain.reviews import (
    BatchReview,
    BatchSnapshot,
    CommitReview,
    Finding,
    LaneSnapshot,
    PlannerSnapshot,
    ReviewGroup,
    ReviewJob,
)
from orbit.agent.domain.spec_folder import (
    SpecCommands,
    read_spec_commands,
    word_session_proofs_unread,
    word_spec_created,
)
from orbit.agent.domain.turn_specs import ROLE_LABEL
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.protocol import (
    BUGS_REVIEWER,
    CODER,
    FINAL_STATUSES,
    OTHER_KIND,
    ActivateSession,
    CancelTurn,
    RunTasks,
    TaskSpec,
    TaskState,
    TurnEndReason,
)
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.agent_fakes import (
    LINT,
    ROLES,
    Call,
    FakeTree,
    board_of,
    checking,
    find_no_uploads,
    holds_of,
    lane_of,
    place_contract,
    send,
    session_for,
)
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, FakeSpecCopies, PlacedSteps
from tests.habitat_path import LOCAL_MIRROR
from tests.history_tree import ROOT, HistoryTree
from tests.merge_hold_helpers import Seen
from tests.session_builders import opened, saved, store_with
from tests.telemetry_helpers import Traced, read_attributes
from tests.waiting import eventually

SESSION = "auth"
TEST_FILE = "spec/bug-regression/test_parse.py"
OTHER_FILE = "spec/bug-regression/test_join.py"
PROOF = Proof(
    session_id=SESSION,
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={TEST_FILE: "def test_parse():\n    assert parse('') == 3\n"},
    command=("uv", "run", "pytest", TEST_FILE),
    place=None,
    note="Why.",
    output="1 failed",
    at=datetime(2026, 3, 14, tzinfo=UTC),
    task="5",
)
LATER_PROOF = replace(
    PROOF,
    finding="F2",
    commit="c2",
    files={OTHER_FILE: "def test_join():\n    assert join([]) == ''\n"},
    command=("uv", "run", "pytest", OTHER_FILE),
    at=datetime(2026, 3, 15, tzinfo=UTC),
)
PROOF_STEP = "Proof F1 of batch-1"
LATER_STEP = "Proof F2 of batch-1"
MARKER = f"spec/{SPEC_MARKER}"
FOLDER = ("uv", "run", "pytest", "spec/bug-regression")
CREATED = word_spec_created(MARKER, SpecCommands({"bug-regression": FOLDER}))
DOCKERFILE = "Dockerfile"
CONFIG = "[verification]\nsteps = []\n"
JOB = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))
FILED = Finding(
    id="F1",
    role=BUGS_REVIEWER,
    title="Crash on empty input",
    body="Why.",
    severity="blocking",
    outcome="filed",
    task="5",
    reported_in="2",
    kind=OTHER_KIND,
    proof="proven",
)
HOLD = FindingHold(BUGS_REVIEWER, "c1", "Fix the crash", "5", "batch-2")
LANE = LaneSnapshot(
    planner=PlannerSnapshot(
        next_batch=3,
        batches={"batch-2": BatchSnapshot(round=1, cap=5, tasks=("5",), filling=False)},
    ),
    jobs={"2": JOB},
    batches={"2": "batch-1"},
    groups={
        "batch-1": ReviewGroup(JOB, lenses=("2",), ended=("2",), findings=(FILED,), stage="merging")
    },
)
TASKS = (
    TaskState(id="1", task=TaskSpec(prompt="Make it faster."), status="completed"),
    TaskState(
        id="2",
        task=TaskSpec(prompt=f"Look at c1 as {BUGS_REVIEWER}.", role=BUGS_REVIEWER),
        status="completed",
        queued_as="review",
    ),
    TaskState(id="5", task=TaskSpec(prompt="Fix the crash."), batch="batch-2"),
)
LANDED = [f"Add feature {number}" for number in range(1, 23)]


async def completes(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("complete_task", summary="Fixed")
    return "completed"


class FailingOnce(PlacedSteps):
    """A step runner failing the first run of each step it names, passing every other run."""

    def __init__(self, *failing: str) -> None:
        super().__init__()
        self.failing = list(failing)

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        outcome = await super().__call__(step, root, place)
        if step.name not in self.failing:
            return outcome
        self.failing.remove(step.name)
        return StepFailed("1 failed", 1)


class FirstStartFails(FakeBuildRuntime):
    """A runtime refusing to start its first container, and starting every later one."""

    def __init__(self) -> None:
        super().__init__()
        self.refused = False

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        if not self.refused:
            self.refused = True
            return await FakeBuildRuntime(start_failure="no space left on device").start(spec)
        return await super().start(spec)


class Fix:
    def __init__(
        self,
        *proofs: Proof,
        steps: PlacedSteps | None = None,
        runtime: FakeBuildRuntime | None = None,
        **record: Any,
    ) -> None:
        self.proofs = proofs
        self.steps = steps or PlacedSteps()
        self.runtime = runtime or FakeBuildRuntime()
        self.tree = FakeTree()
        self.tree.since["c1"] = LANDED
        self.store = store_with(saved(SESSION, *TASKS, **({"reviews": LANE} | record)))
        self.store.holds = (HOLD,)
        self.traced = Traced()
        self.roles = ROLES
        self.mounts: dict[str, Any] = {}

    def open(self, review: bool = True) -> WorkspaceHost:
        session, _, _ = session_for(
            completes,
            tree=self.tree,
            review=review,
            habitat_runtime=self.runtime,
            habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR),
            verification=checking((LINT,), self.steps),
            store=self.store,
            telemetry=self.traced.telemetry,
            roles=self.roles,
            **self.mounts,
        )
        return session

    def coders(self) -> list[ContainerSpec]:
        return [spec for _, spec in self.runtime.started if spec.labels.get(ROLE_LABEL) == CODER]

    def task_span_events(self) -> list[tuple[str, dict[str, Any]]]:
        [span] = [
            span
            for span in self.traced.spans(SpanName.TASK)
            if read_attributes(span)["orbit.task.id"] == "5"
        ]
        return [(event.name, dict(event.attributes or {})) for event in span.events]


Until = Callable[[WorkspaceHost, Seen], bool]


def has_ended(session: WorkspaceHost, seen: Seen) -> bool:
    return True


async def run_fix(fix: Fix, until: Until = has_ended) -> tuple[WorkspaceHost, Seen]:
    for proof in fix.proofs:
        await fix.store.save_proof(proof)
    session = fix.open()
    seen = Seen(session)
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: board_of(session).get("5").status in ("completed", "unverified"))
    await eventually(lambda: board_of(session).get("2").findings[0].outcome != "filed")
    await eventually(lambda: until(session, seen))
    seen.close()
    await session.close()
    return session, seen


def is_open(session: WorkspaceHost, batch: str) -> bool:
    return batch in lane_of(session).planner.open_batches


async def test_a_fix_whose_one_proof_passes_at_the_base_ends_completed_with_no_agent() -> None:
    fix = Fix(PROOF)

    session, _ = await run_fix(fix)

    task = board_of(session).get("5")
    assert (task.status, task.reason) == ("completed", ALREADY_FIXED)
    assert fix.coders() == []
    assert [run.name for run in fix.steps.runs] == [PROOF_STEP]
    assert fix.tree.commits == []
    assert fix.tree.asked_since == [("c1", None)]
    assert task.reason_detail.splitlines() == [
        "Landed since c1, the commit its proofs were made at:",
        *(f"- {subject}" for subject in LANDED[:20]),
        "- and 2 more",
    ]


async def test_a_fix_closed_by_its_proofs_fixes_its_findings_with_the_reason() -> None:
    session, _ = await run_fix(Fix(PROOF))

    [finding] = board_of(session).get("2").findings
    assert (finding.outcome, finding.reason, finding.task) == ("fixed", ALREADY_FIXED, "5")


async def test_a_blocking_finding_closed_by_its_proofs_releases_its_hold() -> None:
    resumed = word_finding_resumed(BUGS_REVIEWER)

    session, seen = await run_fix(Fix(PROOF), lambda _, seen: resumed in seen.notices())

    holds = holds_of(session)
    assert holds is not None and holds.holds == () and not holds.held
    assert seen.notices().count(resumed) == 1


async def test_a_fix_closed_by_its_proofs_counts_as_finished_in_its_batch() -> None:
    session, _ = await run_fix(Fix(PROOF), lambda session, _: not is_open(session, "batch-2"))

    assert not is_open(session, "batch-2")
    assert lane_of(session).snapshot().groups == {}


async def test_a_batch_review_after_a_fix_closed_by_its_proofs_leaves_it_out_of_missing() -> None:
    batch = BatchSnapshot(
        round=1,
        cap=5,
        tasks=("5", "6"),
        finished=frozenset({"6"}),
        commits=("c6",),
        landed=("6",),
        filling=False,
    )
    lane = LANE.model_copy(
        update={"planner": LANE.planner.model_copy(update={"batches": {"batch-2": batch}})}
    )
    landed = TaskState(
        id="6", task=TaskSpec(prompt="Fix the rest."), status="completed", batch="batch-2"
    )
    fix = Fix(PROOF, reviews=lane, tasks=(*TASKS, landed))

    session, _ = await run_fix(fix, lambda session, _: not is_open(session, "batch-2"))

    kinds = [job.kind for job in lane_of(session).snapshot().jobs.values()]
    assert BatchReview("batch-2", reviewed=("6",)) in kinds


async def test_the_landed_commits_are_counted_from_the_earliest_proofs_reviewed_commit() -> None:
    fix = Fix(LATER_PROOF, PROOF)

    session, _ = await run_fix(fix)

    assert board_of(session).get("5").reason == ALREADY_FIXED
    assert fix.tree.asked_since == [("c1", None)]


async def test_a_fix_whose_proofs_pass_with_nothing_landed_since_says_so() -> None:
    fix = Fix(PROOF)
    fix.tree.since.clear()

    session, _ = await run_fix(fix)

    assert board_of(session).get("5").reason_detail == (
        "Nothing landed since c1, the commit its proofs were made at."
    )


async def test_a_fix_whose_landed_commits_git_cant_list_still_closes_saying_why() -> None:
    fix = Fix(PROOF)
    fix.tree.failures["landed_since"] = TreeFailed("bad object c1")

    session, _ = await run_fix(fix)

    task = board_of(session).get("5")
    assert task.reason == ALREADY_FIXED
    assert task.reason_detail == (
        "Orbit couldn't list the commits landed since c1, the commit its proofs were made at:"
        " bad object c1"
    )


async def test_a_fix_with_one_proof_passing_and_one_failing_runs_its_coder() -> None:
    fix = Fix(PROOF, LATER_PROOF, steps=FailingOnce(LATER_STEP))

    session, _ = await run_fix(fix)

    task = board_of(session).get("5")
    assert task.reason != ALREADY_FIXED
    assert len(fix.coders()) == 1
    assert [run.name for run in fix.steps.runs][:2] == [PROOF_STEP, LATER_STEP]
    assert board_of(session).get("2").findings[0].outcome == "fixed"
    assert board_of(session).get("2").findings[0].reason is None


async def test_a_fix_whose_coder_lands_it_records_its_proofs_landed() -> None:
    fix = Fix(PROOF, steps=FailingOnce(PROOF_STEP))

    session, _ = await run_fix(fix)

    assert board_of(session).get("5").status == "completed"
    assert [proof.state for proof in fix.store.finding_proofs.values()] == ["landed"]


async def test_a_fix_whose_sessions_proofs_the_store_cant_read_doesnt_land() -> None:
    fix = Fix(PROOF, steps=FailingOnce(PROOF_STEP))
    await fix.store.save_proof(PROOF)
    session = fix.open()
    await opened(session, ActivateSession(session=SESSION))
    fix.store.proofs_read_failure = "database is locked"
    await send(session, RunTasks())
    await eventually(lambda: board_of(session).get("5").status == "unverified")
    await session.close()

    task = board_of(session).get("5")
    assert (task.status, task.reason) == (
        "unverified",
        word_session_proofs_unread("database is locked"),
    )
    assert [proof.state for proof in fix.store.finding_proofs.values()] == ["confirmed"]


def folderless_tree(copies: FakeSpecCopies) -> HistoryTree:
    tree = HistoryTree(("src/a.py",))
    tree.lasting = {CONFIG_PATH: CONFIG, DOCKERFILE: "FROM python\n"}
    tree.tracked = {ROOT: [*tree.lasting]}

    copies.on_put = tree.take_put
    return tree


async def test_a_fix_lands_the_marker_of_its_sessions_proof_no_task_carries() -> None:
    giving = replace(LATER_PROOF, task=None, folder_command=FOLDER)
    fix = Fix(giving, PROOF, steps=FailingOnce(PROOF_STEP))
    copies = FakeSpecCopies()
    tree = folderless_tree(copies)
    tree.since["c1"] = LANDED
    fix.tree = tree
    handed = HandedFiles(place_contract, copies)
    fix.mounts = {
        "mounts": RunMounts(
            UNREGISTERED_WORKSPACE, FakeCheckouts(), LOCAL_MIRROR, find_no_uploads, handed
        )
    }

    session, seen = await run_fix(fix, lambda _, seen: CREATED in seen.notices())

    assert board_of(session).get("5").status == "completed"
    assert MARKER in tree.touched[tree.base]
    assert read_spec_commands(tree.texts[MARKER]) == SpecCommands({"bug-regression": FOLDER})
    assert seen.notices().count(CREATED) == 1


async def test_a_proof_that_cant_start_leaves_the_coder_to_run_and_is_on_the_span() -> None:
    fix = Fix(PROOF, runtime=FirstStartFails())

    session, _ = await run_fix(fix)

    assert board_of(session).get("5").reason != ALREADY_FIXED
    assert len(fix.coders()) == 1
    assert (
        SpanEventName.PROOF_UNRUN,
        {
            AttributeKey.PROOF_STEP: PROOF_STEP,
            AttributeKey.ERROR_MESSAGE: "no space left on device",
        },
    ) in fix.task_span_events()


async def test_a_fix_resumed_after_a_habitat_wait_doesnt_run_its_proofs_first() -> None:
    wait = HabitatWait(task_id="5", needs=("protoc",), asks=1, state="rerunning")
    fix = Fix(PROOF, habitat_wait=wait)

    session, _ = await run_fix(fix)

    assert board_of(session).get("5").reason != ALREADY_FIXED
    [(_, first), *_] = fix.runtime.started
    assert first.labels.get(ROLE_LABEL) == CODER


async def test_a_fallback_fix_keeping_the_work_it_fixes_doesnt_run_its_proofs_first() -> None:
    fallback = TaskState(id="6", task=TaskSpec(prompt="Fix the crash again."), fixes="5")
    failed = TASKS[2].model_copy(update={"status": "unverified"})
    fix = Fix(PROOF, tasks=(*TASKS[:2], failed, fallback))
    fix.tree.holding = True
    await fix.store.save_proof(PROOF)
    session = fix.open()
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: board_of(session).get("6").status in FINAL_STATUSES)
    await session.close()

    assert board_of(session).get("6").reason != ALREADY_FIXED
    [(_, first), *_] = fix.runtime.started
    assert first.labels.get(ROLE_LABEL) == CODER


async def test_a_proof_carrying_task_of_an_unverified_role_starts_its_coder_first() -> None:
    unverified = ROLES[CODER].model_copy(update={"verify": False})
    fix = Fix(PROOF)
    fix.roles = {**ROLES, CODER: unverified}

    session, _ = await run_fix(fix, lambda _, __: PROOF_STEP in ran_steps(fix))

    assert board_of(session).get("5").reason != ALREADY_FIXED
    [(_, first), *_] = fix.runtime.started
    assert first.labels.get(ROLE_LABEL) == CODER
    assert ran_steps(fix).count(PROOF_STEP) == 1


def ran_steps(fix: Fix) -> list[str]:
    return [run.name for run in fix.steps.runs]


async def test_a_fix_stopped_while_its_proofs_run_first_ends_stopped_with_no_agent() -> None:
    fix = Fix(PROOF)
    fix.steps.gate = asyncio.Event()
    await fix.store.save_proof(PROOF)
    session = fix.open()
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: fix.steps.runs != [])

    await send(session, CancelTurn())
    await eventually(lambda: board_of(session).get("5").status == "cancelled")
    await session.close()

    assert board_of(session).get("5").reason == STOPPED_BY_YOU
    assert fix.coders() == []
    assert [f.outcome for f in board_of(session).get("2").findings if f.outcome == "fixed"] == []


async def test_a_fix_closed_by_its_proofs_without_reviews_still_releases_its_hold() -> None:
    fix = Fix(PROOF)
    await fix.store.save_proof(PROOF)
    session = fix.open(review=False)
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: board_of(session).get("5").status == "completed")
    holds = holds_of(session)
    await session.close()

    assert board_of(session).get("5").reason == ALREADY_FIXED
    assert holds is not None and holds.holds == ()
    assert fix.coders() == []
