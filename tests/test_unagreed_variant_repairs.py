from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, Reply
from orbit.agent.application.run_mounts import HandedFiles, RunMounts
from orbit.agent.application.workspace_host import UNREGISTERED_WORKSPACE, WorkspaceHost
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.reviews import (
    BatchSnapshot,
    CommitReview,
    Finding,
    LaneSnapshot,
    PlannerSnapshot,
    ReviewGroup,
    ReviewJob,
)
from orbit.agent.domain.tools import APPEAL_SPEC, REFER_APPEAL, REPAIR_PROOF
from orbit.agent.domain.verification import StepFailed, StepOutcome, StepPassed, VerificationStep
from orbit.protocol import (
    BUGS_REVIEWER,
    OTHER_KIND,
    PLANNER,
    ActivateSession,
    RunTasks,
    TaskSpec,
    TaskState,
    TurnEndReason,
)
from tests.agent_fakes import (
    LINT,
    Call,
    FakeStore,
    FakeTree,
    Script,
    ScriptedLauncher,
    checking,
    find_no_uploads,
    place_contract,
    send,
    session_for,
    work_lane_of,
)
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, FakeSpecCopies, PlacedSteps
from tests.habitat_path import LOCAL_MIRROR
from tests.session_builders import opened, saved, store_with
from tests.waiting import eventually

SESSION = "auth"
TEST_FILE = "spec/bug-regression/test_parse.py"
OLD_VARIANT = {"spec/bug-regression/test_parse_unverified.py": "def test_unverified(): ...\n"}
NEW_VARIANT_FILE = "spec/bug-regression/test_parse_verified.py"
EDITS: dict[str, str | None] = {
    TEST_FILE: "from app import parse\n\n\ndef test_parse():\n    assert parse('') == 3\n",
    NEW_VARIANT_FILE: "def test_verified(): ...\n",
}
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
    hidden=OLD_VARIANT,
)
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
    TaskState(
        id="2",
        task=TaskSpec(prompt=f"Look at c1 as {BUGS_REVIEWER}.", role=BUGS_REVIEWER),
        status="completed",
        queued_as="review",
    ),
    TaskState(id="5", task=TaskSpec(prompt="Fix the crash."), batch="batch-2"),
)
REPAIRING = {
    "appeal": "A1",
    "files": [TEST_FILE],
    "note": "Imported parse.",
    "hidden": [NEW_VARIANT_FILE],
}
REFERRING = {"appeal": "A1", "reason": "It would assert another value."}


class VariantPassingSteps(PlacedSteps):
    """Steps passing but for the proof's first run, so its coder runs, and the repaired test's
    runs at the reviewed commit, failing on an assertion, so only its new variant, passing there,
    is refused."""

    def __init__(self) -> None:
        super().__init__()
        self.failing = ["Proof F1 of batch-1"]

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        outcome = await super().__call__(step, root, place)
        if step.name in self.failing:
            self.failing.remove(step.name)
            return StepFailed("1 failed", 1)
        if step.name.startswith("Proof run"):
            return StepFailed("E   assert 2 == 3\n1 failed", 1)
        return StepPassed("1 passed") if step.name.startswith("Hidden variant run") else outcome


@dataclass
class Heard:
    repaired: list[Reply] = field(default_factory=list)
    planner: list[str] = field(default_factory=list)


def appeals() -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await call(APPEAL_SPEC, test=TEST_FILE, kind="repair", reason="It imports a moved name.")
        return "completed"

    return script


def repairs(heard: Heard, checkouts: FakeCheckouts, *calls: dict[str, Any]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        copy = next(path for path, commit in reversed(checkouts.made) if "+kept" in commit)
        checkouts.copy_changes[copy] = dict(EDITS)
        for arguments in calls:
            tool = REFER_APPEAL if "reason" in arguments else REPAIR_PROOF
            heard.repaired.append(await call(tool, **arguments))
        return "completed"

    return script


def listens(heard: Heard, launcher: ScriptedLauncher) -> Script:
    async def script(call: Call) -> TurnEndReason:
        [*_, launch] = [each for each in launcher.launches if each.agent.role == PLANNER]
        heard.planner.append(launch.prompt)
        return "completed"

    return script


async def start_repairing(*calls: dict[str, Any]) -> tuple[WorkspaceHost, FakeStore, Heard]:
    """A session whose task 5 carries a proof with a hidden variant, its coder appealing the test
    for a repair, and the repair prover making each of ``calls``; returned once the planner heard
    the appeal."""
    store = store_with(saved(SESSION, *TASKS, reviews=LANE))
    await store.save_proof(PROOF)
    tree = FakeTree()
    tree.since["c1"] = ["Add feature 1"]
    heard, checkouts, copies = Heard(), FakeCheckouts(), FakeSpecCopies()
    mounts = RunMounts(
        UNREGISTERED_WORKSPACE,
        checkouts,
        LOCAL_MIRROR,
        find_no_uploads,
        HandedFiles(place_contract, copies),
    )
    session, _, launcher = session_for(
        appeals(),
        repairs(heard, checkouts, *calls),
        tree=tree,
        habitat_runtime=FakeBuildRuntime(),
        habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR, copies),
        mounts=mounts,
        verification=checking((LINT,), VariantPassingSteps()),
        store=store,
        review=True,
    )
    launcher.planner_turns = [listens(heard, launcher)] * 3
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: len(heard.planner) == 1)
    return session, store, heard


async def read_stored_variant(store: FakeStore) -> dict[str, str]:
    stored = await store.load_proof(1)
    assert stored is not None
    return dict(stored.proof.hidden)


async def test_a_repair_whose_new_variant_is_refused_leaves_the_old_variant_stored() -> None:
    session, store, heard = await start_repairing(REPAIRING)

    [reply] = heard.repaired
    assert reply.is_error
    assert await read_stored_variant(store) == OLD_VARIANT
    await session.close()


async def test_a_refused_variants_repair_then_referred_leaves_the_appeal_and_old_variant() -> None:
    session, store, heard = await start_repairing(REPAIRING, REFERRING)

    refused, referred = heard.repaired
    assert refused.is_error and not referred.is_error
    lane = work_lane_of(session)
    assert lane is not None
    [appeal] = lane.appeals.appeals
    assert (appeal.state, appeal.agreed) == ("open", {})
    assert await read_stored_variant(store) == OLD_VARIANT
    await session.close()
