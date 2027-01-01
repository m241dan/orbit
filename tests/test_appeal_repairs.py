import asyncio
import json
from collections.abc import Callable, Collection
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.application.appeal_repairs import AppealRepairs
from orbit.agent.application.appeals import Appeals
from orbit.agent.application.check_slots import CheckSlots
from orbit.agent.application.control_plane import PlaneParts
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, FindCapacity, Reply, StoreFailed
from orbit.agent.application.proof_runs import REPAIR_RUN, VARIANT_REPAIR_RUN
from orbit.agent.application.run_mounts import HandedFiles, RunMounts
from orbit.agent.application.workspace_host import UNREGISTERED_WORKSPACE, WorkspaceHost
from orbit.agent.domain.appeals import (
    NO_CHANGER,
    NO_PROVER,
    NOT_THE_REPAIRER,
    NOTHING_TO_REPAIR,
    Appeal,
    word_repair_refusal,
    word_repair_waiting,
)
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.habitat_settings import find_memory_sizes
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.mounts import SpecMount
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.proving import MAX_PROOF_BYTES, MAX_PROOF_FILES, TOO_MANY_FILES
from orbit.agent.domain.repairs import (
    RepairRequest,
    word_no_rule_command,
    word_repair_proofs_unread,
    word_variant_unsaved,
)
from orbit.agent.domain.reviews import (
    BatchSnapshot,
    CommitReview,
    Finding,
    LaneSnapshot,
    PlannerSnapshot,
    ReviewGroup,
    ReviewJob,
)
from orbit.agent.domain.roles import Role
from orbit.agent.domain.tools import ANSWER_APPEAL, APPEAL_SPEC, REFER_APPEAL, REPAIR_PROOF
from orbit.agent.domain.verification import StepFailed, StepOutcome, StepPassed, VerificationStep
from orbit.protocol import (
    APPEAL_ORIGIN,
    BUGS_REVIEWER,
    INVALID,
    OTHER_KIND,
    PLANNER,
    PROVER,
    ActivateSession,
    CommandRefused,
    RemoveTask,
    RunTasks,
    TaskSpec,
    TaskState,
    TaskStatus,
    TurnEndReason,
)
from tests.agent_fakes import (
    LINT,
    ROLES,
    ROOMY_HABITAT,
    Call,
    FakeStore,
    FakeTree,
    Script,
    ScriptedLauncher,
    board_of,
    checking,
    events_until,
    find_no_uploads,
    of_type,
    place_contract,
    send,
    served,
    session_for,
    work_lane_of,
)
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, FakeSpecCopies, PlacedSteps
from tests.habitat_path import LOCAL_HABITATS, LOCAL_MIRROR
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import Seen
from tests.session_builders import opened, saved, store_with
from tests.waiting import eventually

SESSION = "auth"
TEST_FILE = "spec/bug-regression/test_parse.py"
TEST_TEXT = "def test_parse():\n    assert parse('') == 3\n"
NEW_TEXT = "from app import parse\n\n\ndef test_parse():\n    assert parse('') == 3\n"
PYTEST = ("uv", "run", "pytest", TEST_FILE)
RULE_FILE = "spec/lint/no_bare_except.py"
FLAG_FILE = "spec/lint/flag.py"
ACCEPT_FILE = "spec/lint/accept.py"
RULE_FILES = {RULE_FILE: "rule", FLAG_FILE: "try: x\nexcept: y\n", ACCEPT_FILE: "x = 1\n"}
RULE_COMMAND = ("ruff", "check", "--ignore-noqa", "--config", RULE_FILE)
REASON = "The test imports parse from a module the task renames."
PROOF = Proof(
    session_id=SESSION,
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={TEST_FILE: TEST_TEXT},
    command=PYTEST,
    place=None,
    note="Why.",
    output="1 failed",
    at=datetime(2026, 3, 14, tzinfo=UTC),
    task="5",
)
RULE_PROOF = replace(PROOF, kind="rule", files=RULE_FILES, command=RULE_COMMAND, place="src/app.py")
PROOF_STEP = "Proof F1 of batch-1"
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
    TaskState(id="1", task=TaskSpec(prompt="Make it faster."), status="completed"),
    TaskState(
        id="2",
        task=TaskSpec(prompt=f"Look at c1 as {BUGS_REVIEWER}.", role=BUGS_REVIEWER),
        status="completed",
        queued_as="review",
    ),
    TaskState(id="5", task=TaskSpec(prompt="Fix the crash."), batch="batch-2"),
)
CHANGE_NOTE = "Import parse from app, where the task moves it."
REPAIR_NOTE = "Imported parse from app."
ASSERTED = StepFailed("E   assert 2 == 3\n1 failed", 1)
LATE_FILE = "src/late.py"
VARIANT_STEP = "Hidden variant of F1"
OLD_VARIANT_FILE = "spec/bug-regression/test_parse_unverified.py"
OLD_VARIANT_TEXT = "def test_parse_unverified():\n    assert root() == 'unverified'\n"
NEW_VARIANT_FILE = "spec/bug-regression/test_parse_verified.py"
NEW_VARIANT_TEXT = (
    "from app import parse\n\n\ndef test_parse_verified():\n    assert parse('\\n') == 3\n"
)
LATE_TEXT = "LATE = True\n"


class RepairSteps(PlacedSteps):
    """Steps passing but for the first run of the proof's own step, so its coder runs; a proof's
    confirmation runs come out as :attr:`proof_outcomes` say, failing on an assertion once they
    run out, a repair's run on the coder's work as :attr:`repair_outcomes` say, passing once they
    run out, and a rule's runs as :attr:`outcomes` names them, but in a hidden variant's checkout
    as :attr:`hidden_outcomes` names them; each repair run's command is in
    :attr:`repair_commands`, and each run's name and command in :attr:`commands`. A repair run
    fails collecting the spec folder unless :attr:`checkouts` wrote its checkout holding each of
    :attr:`collected`'s texts."""

    def __init__(self) -> None:
        super().__init__()
        self.failing = [PROOF_STEP]
        self.proof_outcomes: list[StepOutcome] = []
        self.repair_outcomes: list[StepOutcome] = []
        self.repair_commands: list[tuple[str, ...]] = []
        self.commands: list[tuple[str, tuple[str, ...]]] = []
        self.variant_outcomes: list[StepOutcome] = []
        self.hidden_outcomes: dict[str, StepOutcome] = {}
        self.copies: FakeSpecCopies | None = None
        self.checkouts: FakeCheckouts | None = None
        self.collected: dict[str, str] = {}

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        outcome = await super().__call__(step, root, place)
        self.commands.append((step.name, step.command))
        if step.name in self.failing:
            self.failing.remove(step.name)
            return StepFailed("1 failed", 1)
        return (
            self._run_hidden(step.name, root)
            or self._run_confirmation(step, root)
            or self._run_variant(step.name)
            or outcome
        )

    def _run_hidden(self, name: str, root: str) -> StepOutcome | None:
        return self.hidden_outcomes.get(name) if "/hidden-" in root else None

    def _run_confirmation(self, step: VerificationStep, root: str) -> StepOutcome | None:
        if step.name.startswith("Proof run"):
            return self.proof_outcomes.pop(0) if self.proof_outcomes else ASSERTED
        if step.name == REPAIR_RUN:
            self.repair_commands.append(step.command)
            return self._fail_collecting(root) or (
                self.repair_outcomes.pop(0) if self.repair_outcomes else StepPassed("1 passed")
            )
        return None

    def _fail_collecting(self, root: str) -> StepOutcome | None:
        held = self._read_written(root)
        missing = next(
            (path for path, text in self.collected.items() if held.get(path) != text), None
        )
        if missing is None:
            return None
        return StepFailed(f"ERROR collecting {missing}\nImportError: cannot import name", 2)

    def _read_written(self, root: str) -> dict[str, str | None]:
        written = [] if self.checkouts is None else self.checkouts.written
        return {
            path: text
            for checkout, files in written
            if checkout == root
            for path, text in files.items()
        }

    def _run_variant(self, name: str) -> StepOutcome | None:
        """A variant's run: at the reviewed commit as :attr:`variant_outcomes` say, failing on an
        assertion once they run out; on the coder's work passing; and in a coder's check failing
        while the variant laid out is the old one, which asserts the old behaviour."""
        if name.startswith("Hidden variant run ") and name != VARIANT_REPAIR_RUN:
            return self.variant_outcomes.pop(0) if self.variant_outcomes else ASSERTED
        if name == VARIANT_STEP and self._is_old_variant_laid_out():
            return StepFailed(f"FAILED {OLD_VARIANT_FILE} - assert 2 == 3", 1)
        return None

    def _is_old_variant_laid_out(self) -> bool:
        variants = [] if self.copies is None else self.copies.variants
        return bool(variants) and OLD_VARIANT_FILE in variants[-1][2].files


def list_rule_commands(steps: RepairSteps) -> list[tuple[str, tuple[str, ...]]]:
    return [(name, command) for name, command in steps.commands if name.startswith("Rule ")]


@dataclass
class Heard:
    """What the agents were told: each coder's brief, each appeal reply, each repair prover's brief
    and reply, each planner prompt and each answer reply."""

    tasks: list[str] = field(default_factory=list)
    appeals: list[Reply] = field(default_factory=list)
    repairs: list[str] = field(default_factory=list)
    repaired: list[Reply] = field(default_factory=list)
    planner: list[str] = field(default_factory=list)
    answers: list[Reply] = field(default_factory=list)


def appeals(heard: Heard, kind: str = "behaviour", test: str = TEST_FILE) -> Script:
    async def script(call: Call) -> TurnEndReason:
        heard.tasks.append((await call("get_task")).text)
        arguments = {"test": test, "kind": kind, "reason": REASON}
        heard.appeals.append(await call(APPEAL_SPEC, **arguments))
        return "completed"

    return script


def completes(heard: Heard) -> Script:
    async def script(call: Call) -> TurnEndReason:
        heard.tasks.append((await call("get_task")).text)
        await call("complete_task", summary="Fixed")
        return "completed"

    return script


def repairs(
    heard: Heard, checkouts: FakeCheckouts, edits: dict[str, str | None], *calls: dict[str, Any]
) -> Script:
    """A repair prover whose copy holds ``edits``, making each of ``calls`` to repair_proof, or to
    refer_appeal for one carrying a reason."""

    async def script(call: Call) -> TurnEndReason:
        heard.repairs.append((await call("get_task")).text)
        copy = next(path for path, commit in reversed(checkouts.made) if "+kept" in commit)
        checkouts.copy_changes[copy] = dict(edits)
        for arguments in calls:
            tool = REFER_APPEAL if "reason" in arguments else REPAIR_PROOF
            heard.repaired.append(await call(tool, **arguments))
        return "completed"

    return script


def repairing(files: tuple[str, ...] = (TEST_FILE,)) -> dict[str, Any]:
    return {"appeal": "A1", "files": list(files), "note": REPAIR_NOTE}


def answers(
    heard: Heard, launcher: ScriptedLauncher, gate: asyncio.Event, given: list[Any]
) -> Script:
    async def script(call: Call) -> TurnEndReason:
        [*_, launch] = [each for each in launcher.launches if each.agent.role == PLANNER]
        heard.planner.append(launch.prompt)
        await gate.wait()
        for arguments in given:
            heard.answers.append(await call(ANSWER_APPEAL, **arguments))
        return "completed"

    return script


def listens(heard: Heard, launcher: ScriptedLauncher) -> Script:
    async def script(call: Call) -> TurnEndReason:
        [*_, launch] = [each for each in launcher.launches if each.agent.role == PLANNER]
        heard.planner.append(launch.prompt)
        return "completed"

    return script


@dataclass
class Rig:
    session: WorkspaceHost
    launcher: ScriptedLauncher
    tree: FakeTree
    checkouts: FakeCheckouts
    copies: FakeSpecCopies
    steps: RepairSteps
    seen: Seen
    heard: Heard
    gate: asyncio.Event
    given: list[Any]
    store: FakeStore

    def task(self) -> TaskState:
        return board_of(self.session).get("5")

    def appeal(self) -> Appeal:
        lane = work_lane_of(self.session)
        assert lane is not None
        [appeal] = lane.appeals.appeals
        return appeal

    def repair_tasks(self) -> list[TaskState]:
        return [t for t in board_of(self.session).tasks if t.origin == APPEAL_ORIGIN]

    def answer(self, verdict: str, note: str) -> None:
        self.given.append({"appeal": "A1", "verdict": verdict, "note": note})
        self.gate.set()

    def mounted(self) -> list[SpecMount]:
        return [spec for _, spec in self.copies.written]

    async def close(self) -> None:
        self.seen.close()
        await self.session.close()


Cast = Callable[[Heard, FakeCheckouts], tuple[Script, ...]]
"""The agents of a session, coders and repair provers alike in launch order, given what they
heard and the checkouts their copies are among."""


@dataclass(frozen=True)
class Gates:
    """The runtime's memory ``capacity`` a session's containers start through, and the check
    ``slots`` its runs take."""

    capacity: FindCapacity
    slots: CheckSlots


def serve_gated(session: WorkspaceHost, gates: Gates) -> None:
    served(
        session, parts=PlaneParts(habitat=replace(ROOMY_HABITAT, container_capacity=gates.capacity))
    )
    session.check_slots = gates.slots


@dataclass(frozen=True)
class Placed:
    """A rig's session, not yet opened, with what its agents and runs reach."""

    session: WorkspaceHost
    launcher: ScriptedLauncher
    tree: FakeTree
    checkouts: FakeCheckouts
    copies: FakeSpecCopies
    steps: RepairSteps
    heard: Heard
    store: FakeStore


async def place_rig(
    cast: Cast,
    proof: Proof | None = PROOF,
    tree: FakeTree | None = None,
    others: tuple[Proof, ...] = (),
    **options: Any,
) -> Placed:
    """A session in ``tree`` whose task 5 carries ``proof``, if any, failing at first so its coder
    runs, holding the ``others`` proofs too, whose agents play ``cast``; ``options`` go to the
    session."""
    store = store_with(saved(SESSION, *TASKS, reviews=LANE))
    for saved_proof in (proof, *others):
        if saved_proof is not None:
            await store.save_proof(saved_proof)
    tree = tree or FakeTree()
    tree.since["c1"] = ["Add feature 1"]
    heard, checkouts, copies, steps = Heard(), FakeCheckouts(), FakeSpecCopies(), RepairSteps()
    steps.copies = copies
    steps.checkouts = checkouts
    handed = HandedFiles(place_contract, copies)
    mounts = RunMounts(UNREGISTERED_WORKSPACE, checkouts, LOCAL_MIRROR, find_no_uploads, handed)
    session, _, launcher = session_for(
        *cast(heard, checkouts),
        tree=tree,
        habitat_runtime=FakeBuildRuntime(),
        habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR, copies),
        mounts=mounts,
        verification=checking((LINT,), steps),
        store=store,
        **({"review": True} | options),
    )
    return Placed(session, launcher, tree, checkouts, copies, steps, heard, store)


async def open_rig(placed: Placed) -> Rig:
    """Open ``placed``'s session and run its tasks; the planner hears its first message in a turn
    held until :meth:`Rig.answer`, and any later one in a turn that only listens."""
    session, launcher, heard = placed.session, placed.launcher, placed.heard
    gate, given = asyncio.Event(), list[Any]()
    launcher.planner_turns = [
        answers(heard, launcher, gate, given),
        *[listens(heard, launcher)] * 3,
    ]
    seen = Seen(session)
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    return Rig(
        session,
        launcher,
        placed.tree,
        placed.checkouts,
        placed.copies,
        placed.steps,
        seen,
        heard,
        gate,
        given,
        placed.store,
    )


async def start_rig(
    cast: Cast,
    proof: Proof | None = PROOF,
    tree: FakeTree | None = None,
    others: tuple[Proof, ...] = (),
    **options: Any,
) -> Rig:
    """A session placed as :func:`place_rig` places it, opened as :func:`open_rig` opens it."""
    return await open_rig(await place_rig(cast, proof, tree, others, **options))


def changed_then_completes(heard: Heard, checkouts: FakeCheckouts) -> tuple[Script, ...]:
    return (
        appeals(heard),
        repairs(heard, checkouts, {TEST_FILE: NEW_TEXT}, repairing()),
        completes(heard),
    )


async def test_a_change_answer_queues_a_repair_in_a_copy_holding_the_coders_kept_work() -> None:
    rig = await start_rig(changed_then_completes)
    await eventually(lambda: len(rig.heard.planner) == 1)

    rig.answer("change", CHANGE_NOTE)
    await eventually(lambda: len(rig.heard.repairs) == 1)

    [answered] = rig.heard.answers
    assert not answered.is_error and "goes to a prover" in answered.text
    [repair] = rig.repair_tasks()
    assert (repair.task.role, repair.origin) == (PROVER, APPEAL_ORIGIN)
    for said in ("A1", "task 5", TEST_FILE, TEST_TEXT, REASON, CHANGE_NOTE, "repair_proof"):
        assert said in rig.heard.repairs[0]
    assert rig.tree.saved_work == ["refs/orbit/appeals/A1"]
    [(copy, commit)] = [made for made in rig.checkouts.made if "+kept" in made[1]]
    assert commit == "base+kept1"
    assert (copy, {TEST_FILE: TEST_TEXT}) in [
        (checkout, files) for checkout, _, files in rig.copies.puts
    ]
    await rig.close()


async def changed_rig() -> Rig:
    rig = await start_rig(changed_then_completes)
    await eventually(lambda: len(rig.heard.planner) == 1)
    rig.answer("change", CHANGE_NOTE)
    await eventually(lambda: rig.task().status == "completed")
    return rig


async def test_a_change_repaired_failing_three_times_at_the_reviewed_commit_is_agreed() -> None:
    rig = await changed_rig()

    assert rig.heard.repaired == [
        Reply(
            f"Orbit confirmed your repair of {TEST_FILE}: appeal A1 is answered, and task 5"
            " carries on. End your turn now."
        )
    ]
    proof_runs = [run for run in rig.steps.runs if run.name.startswith("Proof run")]
    [(checkout, commit)] = [made for made in rig.checkouts.made if "/repair-" in made[0]]
    assert (len(proof_runs), commit) == (3, "c1")
    assert (checkout, {TEST_FILE: NEW_TEXT}) in rig.checkouts.written
    appeal = rig.appeal()
    assert (appeal.state, appeal.verdict, appeal.answered_by) == ("answered", "change", "planner")
    assert appeal.agreed == {TEST_FILE: NEW_TEXT}
    notice = f"{TEST_FILE} was changed on appeal A1, agreed by the planner: {CHANGE_NOTE[:-1]}."
    await eventually(lambda: notice in rig.seen.notices())
    await rig.close()


async def test_an_agreed_change_reaches_the_coders_next_agent_its_mount_and_its_commit() -> None:
    rig = await changed_rig()

    assert "was answered change by the planner" in rig.heard.tasks[1]
    first, *_, last = rig.mounted()
    assert (first.files.get(TEST_FILE), last.files.get(TEST_FILE)) == (TEST_TEXT, NEW_TEXT)
    landed = [files for checkout, _, files in rig.copies.puts if checkout == FakeTree.path]
    assert landed[-1][TEST_FILE] == NEW_TEXT
    assert rig.tree.commits
    await rig.close()


def repair_appealed(
    edits: dict[str, str | None], *calls: dict[str, Any], test: str = TEST_FILE
) -> Cast:
    def cast(heard: Heard, checkouts: FakeCheckouts) -> tuple[Script, ...]:
        return (
            appeals(heard, "repair", test),
            repairs(heard, checkouts, edits, *calls),
            completes(heard),
        )

    return cast


async def test_a_repair_appeal_goes_straight_to_a_repair_task_not_the_planner() -> None:
    rig = await start_rig(repair_appealed({TEST_FILE: NEW_TEXT}, repairing()))
    await eventually(lambda: len(rig.heard.repairs) == 1)

    [appealed] = rig.heard.appeals
    assert not appealed.is_error and "to a prover" in appealed.text
    assert "refer_appeal" in rig.heard.repairs[0]
    assert rig.heard.planner == []
    await eventually(lambda: rig.task().status == "completed")
    appeal = rig.appeal()
    assert (appeal.kind, appeal.answered_by, appeal.note) == ("repair", "prover", REPAIR_NOTE)
    notice = f"{TEST_FILE} was changed on appeal A1, agreed by the prover: {REPAIR_NOTE[:-1]}."
    await eventually(lambda: notice in rig.seen.notices())
    await rig.close()


def appeals_then_writes(heard: Heard, tree: FakeTree, held: asyncio.Event) -> Script:
    """A coder appealing for a repair that, once its appeal is answered, writes a file in its
    worktree when ``held`` is set, then ends its run."""

    async def script(call: Call) -> TurnEndReason:
        heard.tasks.append((await call("get_task")).text)
        arguments = {"test": TEST_FILE, "kind": "repair", "reason": REASON}
        heard.appeals.append(await call(APPEAL_SPEC, **arguments))
        await held.wait()
        tree.worktree[LATE_FILE] = LATE_TEXT
        return "completed"

    return script


def writes_late(tree: FakeTree, held: asyncio.Event) -> Cast:
    def cast(heard: Heard, checkouts: FakeCheckouts) -> tuple[Script, ...]:
        return (
            appeals_then_writes(heard, tree, held),
            repairs(heard, checkouts, {TEST_FILE: NEW_TEXT}, repairing()),
            completes(heard),
        )

    return cast


def find_checkout_commit(rig: Rig, kind: str) -> str:
    [commit] = [commit for path, commit in rig.checkouts.made if f"/{kind}-" in path]
    return commit


async def test_a_repair_starts_only_once_the_appealing_run_has_ended_holding_its_last_writes() -> (
    None
):
    tree, held = FakeTree(), asyncio.Event()
    rig = await start_rig(writes_late(tree, held), replace(PROOF, state="landed"), tree)
    await eventually(lambda: len(rig.repair_tasks()) == 1)
    await quiet_within(0.15)

    assert not [each for each in rig.launcher.launches if each.agent.role == PROVER]
    assert rig.tree.saved_work == []
    held.set()
    await eventually(lambda: rig.task().status == "completed")

    assert rig.tree.saved_work == ["refs/orbit/appeals/A1"]
    copied = find_checkout_commit(rig, "copy")
    assert copied == find_checkout_commit(rig, "repair") == "base+kept1"
    assert rig.tree.files[(copied, LATE_FILE)] == LATE_TEXT
    assert rig.appeal().state == "answered"
    assert (rig.tree.dropped_work, rig.tree.work_refs) == (["refs/orbit/appeals/A1"], {})
    await rig.close()


async def test_a_repair_appeal_waits_for_its_repair_until_the_prover_answers() -> None:
    rig = await start_rig(repair_appealed({TEST_FILE: NEW_TEXT}))
    await eventually(lambda: len(rig.heard.repairs) == 1)

    await eventually(lambda: rig.task().reason == word_repair_waiting("A1"))
    await rig.close()


async def test_a_referred_repair_sends_the_planner_one_message_and_leaves_the_appeal_open() -> None:
    referring = {"appeal": "A1", "reason": "It would assert another value."}
    rig = await start_rig(repair_appealed({}, referring))
    await eventually(lambda: len(rig.heard.planner) == 1)

    assert rig.heard.repaired == [Reply("Orbit sent appeal A1 to the planner. End your turn now.")]
    [message] = rig.heard.planner
    assert "A prover passed it to you: It would assert another value." in message
    assert rig.appeal().state == "open"
    await eventually(lambda: rig.repair_tasks()[0].status == "completed")
    assert len(rig.heard.planner) == 1
    assert rig.appeal().state == "open"
    await rig.close()


@dataclass(frozen=True)
class Runs:
    """How a repair's confirmation runs come out: its ``proof`` runs at the reviewed commit, its
    ``repair`` run on the coder's work, and a rule's runs by name, ``rule``."""

    proof: tuple[StepOutcome, ...] = ()
    repair: tuple[StepOutcome, ...] = ()
    rule: tuple[tuple[str, StepOutcome], ...] = ()


NO_RUNS = Runs()


@dataclass(frozen=True)
class Repair:
    """A repair handed in for ``files`` of appeal ``appeal``, its copy holding ``edits``."""

    edits: dict[str, str | None]
    files: tuple[str, ...] = (TEST_FILE,)
    appeal: str = "A1"

    def request(self) -> dict[str, Any]:
        return repairing(self.files) | {"appeal": self.appeal}


async def refused_repair(
    repair: Repair,
    proof: Proof | None = PROOF,
    runs: Runs = NO_RUNS,
    tree: FakeTree | None = None,
    others: tuple[Proof, ...] = (),
) -> tuple[Rig, Reply]:
    """``repair`` of ``proof``'s test, the session holding the ``others`` proofs too, its runs
    coming out as ``runs`` say; returned once its prover ended and the planner heard the
    appeal."""
    cast = repair_appealed(repair.edits, repair.request(), test=repair.files[0])
    rig = await start_rig(cast, proof, tree, others)
    rig.steps.proof_outcomes = list(runs.proof)
    rig.steps.repair_outcomes = list(runs.repair)
    rig.steps.outcomes = dict(runs.rule)
    await eventually(lambda: len(rig.heard.planner) == 1)
    [reply] = rig.heard.repaired
    return rig, reply


def assert_left_to_the_planner(rig: Rig) -> None:
    appeal = rig.appeal()
    assert (appeal.state, appeal.agreed) == ("open", {})
    assert "The prover's repair ended without an answer" in rig.heard.planner[0]
    assert rig.task().status == "pending"


async def test_a_repaired_unlanded_proof_passing_at_the_reviewed_commit_is_refused() -> None:
    runs = Runs(proof=(StepPassed("1 passed"),) * 3)

    rig, reply = await refused_repair(Repair({TEST_FILE: NEW_TEXT}), runs=runs)

    assert reply == Reply("The test passed at c1, so it doesn't show the bug.", is_error=True)
    assert_left_to_the_planner(rig)
    await rig.close()


async def test_a_repaired_landed_test_failing_to_start_on_the_coders_work_is_refused() -> None:
    runs = Runs(repair=(StepFailed("ImportError: cannot import name 'parse'", 2),))

    rig, reply = await refused_repair(
        Repair({TEST_FILE: NEW_TEXT}), proof=replace(PROOF, state="landed"), runs=runs
    )

    assert reply == Reply("The test failed before any test body ran: ImportError.", is_error=True)
    [(checkout, commit)] = [made for made in rig.checkouts.made if "/repair-" in made[0]]
    assert commit == "base+kept1"
    assert (checkout, {TEST_FILE: NEW_TEXT}) in rig.checkouts.written
    assert_left_to_the_planner(rig)
    await rig.close()


async def test_a_repair_refused_for_another_spec_files_collection_error_names_that_file() -> None:
    other = "spec/bug-regression/test_other.py"
    output = f"___ ERROR collecting {other} ___\nE   ImportError: cannot import name 'x'\n"
    runs = Runs(repair=(StepFailed(output, 2),))

    rig, reply = await refused_repair(
        Repair({TEST_FILE: NEW_TEXT}), proof=replace(PROOF, state="landed"), runs=runs
    )

    assert reply == Reply(
        f"The test failed before any test body ran: error collecting {other}.", is_error=True
    )
    await rig.close()


async def test_a_rule_repair_whose_accept_example_is_flagged_is_refused() -> None:
    flagged = StepFailed("accept.py:1: E722", 1)
    runs = Runs(
        rule=(
            ("Rule on its flag example", StepFailed("flag.py:2: E722", 1)),
            ("Rule on its accept example", flagged),
        )
    )

    rig, reply = await refused_repair(
        Repair({RULE_FILE: "stricter rule"}, (RULE_FILE,)), proof=RULE_PROOF, runs=runs
    )

    assert reply == Reply("The rule flagged its accept example, which it must pass.", is_error=True)
    assert "only this rule's files" in rig.heard.repairs[0]
    assert_left_to_the_planner(rig)
    await rig.close()


async def test_a_repair_naming_a_file_other_than_the_appealed_test_is_refused() -> None:
    rig, reply = await refused_repair(
        Repair({TEST_FILE: NEW_TEXT, "src/app.py": "x"}, (TEST_FILE, "src/app.py"))
    )

    assert reply == Reply(
        f"src/app.py isn't the appealed test's; a repair may edit only {TEST_FILE}.",
        is_error=True,
    )
    assert not any("/repair-" in path for path, _ in rig.checkouts.made)
    assert_left_to_the_planner(rig)
    await rig.close()


async def test_a_landed_test_repaired_to_pass_on_the_coders_work_is_agreed() -> None:
    rig = await start_rig(
        repair_appealed({TEST_FILE: NEW_TEXT}, repairing()), replace(PROOF, state="landed")
    )

    await eventually(lambda: rig.task().status == "completed")

    [repair_run] = [run for run in rig.steps.runs if run.name == REPAIR_RUN]
    assert not [run for run in rig.steps.runs if run.name.startswith("Proof run")]
    assert repair_run.root.endswith("/repair-6")
    assert rig.appeal().agreed == {TEST_FILE: NEW_TEXT}
    await rig.close()


async def find_one_container() -> Memory:
    limit = find_memory_sizes(LOCAL_HABITATS).pod
    assert limit is not None
    return limit


async def test_a_repairs_runs_borrow_the_memory_its_provers_turn_holds() -> None:
    gates = Gates(find_one_container, CheckSlots(1))
    cast = repair_appealed({TEST_FILE: NEW_TEXT}, repairing())

    placed = await place_rig(cast, replace(PROOF, state="landed"))
    serve_gated(placed.session, gates)

    rig = await open_rig(placed)
    await eventually(lambda: rig.task().status == "completed")

    [repair_run] = [run for run in rig.steps.runs if run.name == REPAIR_RUN]
    assert repair_run.root.endswith("/repair-6")
    assert rig.appeal().agreed == {TEST_FILE: NEW_TEXT}
    await rig.close()


async def test_a_repair_of_another_appeal_is_refused() -> None:
    rig, reply = await refused_repair(Repair({TEST_FILE: NEW_TEXT}, appeal="A9"))

    assert reply == Reply(NOT_THE_REPAIRER, is_error=True)
    assert_left_to_the_planner(rig)
    await rig.close()


async def test_a_repair_left_unchanged_in_the_copy_is_refused() -> None:
    rig, reply = await refused_repair(Repair({}))

    assert reply == Reply(
        f"{TEST_FILE} isn't among your copy's changes; edit the test, then name it.",
        is_error=True,
    )
    await rig.close()


async def test_a_repair_too_large_for_a_proof_is_refused() -> None:
    rig, reply = await refused_repair(Repair({TEST_FILE: "x" * (MAX_PROOF_BYTES + 1)}))

    assert reply.is_error and reply.text.startswith("Your proof's files hold")
    await rig.close()


def repair_unreadable(failure: str) -> Cast:
    """A repair appealed whose prover's copy git fails reading, with ``failure``, from the
    prover's start."""

    def cast(heard: Heard, checkouts: FakeCheckouts) -> tuple[Script, ...]:
        repair = repairs(heard, checkouts, {TEST_FILE: NEW_TEXT}, repairing())

        async def unreadable(call: Call) -> TurnEndReason:
            checkouts.read_failure = failure
            return await repair(call)

        return (appeals(heard, "repair", TEST_FILE), unreadable, completes(heard))

    return cast


async def test_a_repair_git_cant_read_from_the_copy_is_refused_saying_why() -> None:
    rig = await start_rig(repair_unreadable("bad index"))
    await eventually(lambda: len(rig.heard.planner) == 1)

    assert rig.heard.repaired == [Reply("Git failed reading your repair: bad index", is_error=True)]
    await rig.close()


def folder_tree(marker: str = "") -> FakeTree:
    """A tree whose base, its head and the coder's kept work hold the spec folder with a test and
    ``marker``, empty unless given."""
    tree = FakeTree()
    tree.tracked = {tree.base: ["spec/orbit.toml", TEST_FILE]}
    tree.files = {
        (commit, path): text
        for commit in (tree.base, "base+kept1")
        for path, text in ((TEST_FILE, TEST_TEXT), ("spec/orbit.toml", marker))
    }
    return tree


async def test_a_repair_of_a_folder_test_nothing_runs_cant_be_confirmed() -> None:
    rig, reply = await refused_repair(Repair({TEST_FILE: NEW_TEXT}), None, tree=folder_tree())

    assert reply == Reply(
        f"Nothing runs the spec folder's bug-regression folder, so Orbit can't confirm a repair"
        f" of {TEST_FILE}.",
        is_error=True,
    )
    assert rig.copies.puts == []
    await rig.close()


FOLDER_PYTEST = ("uv", "run", "pytest", "spec/bug-regression")
TESTS_MARKER = '[bug-regression]\ncommand = ["uv", "run", "pytest", "spec/bug-regression"]\n'


async def test_a_folder_test_repair_runs_by_the_markers_command_on_the_coders_work() -> None:
    cast = repair_appealed({TEST_FILE: NEW_TEXT}, repairing())
    rig = await start_rig(cast, None, folder_tree(TESTS_MARKER))
    await eventually(lambda: rig.task().status == "completed")

    assert rig.steps.repair_commands == [FOLDER_PYTEST]
    [(checkout, commit)] = [made for made in rig.checkouts.made if "/repair-" in made[0]]
    assert commit == "base+kept1"
    assert (checkout, {TEST_FILE: NEW_TEXT}) in rig.checkouts.written
    appeal = rig.appeal()
    assert (appeal.state, appeal.agreed) == ("answered", {TEST_FILE: NEW_TEXT})
    await rig.close()


KEPT_PYTEST = ("uv", "run", "pytest", "-x", "spec/bug-regression")
KEPT_MARKER = '[bug-regression]\ncommand = ["uv", "run", "pytest", "-x", "spec/bug-regression"]\n'
LINT_TABLE = '[lint]\ncommand = ["ruff", "check", "spec/lint"]\n'
FOLDER_RULE_PROOF = replace(RULE_PROOF, folder_command=("ruff", "check", "spec/lint"))


def kept_marker_tree() -> FakeTree:
    """A folder tree whose base's marker runs its tests by one command and whose coder's kept work
    holds the test with a marker running them by another."""
    tree = folder_tree(TESTS_MARKER)
    kept = {"spec/orbit.toml": KEPT_MARKER, TEST_FILE: TEST_TEXT}
    tree.tracked["base+kept1"] = list(kept)
    tree.files |= {("base+kept1", path): text for path, text in kept.items()}
    return tree


async def test_a_repair_is_given_and_judged_by_the_spec_folder_at_the_coders_kept_work() -> None:
    cast = repair_appealed({TEST_FILE: NEW_TEXT}, repairing())
    rig = await start_rig(cast, FOLDER_RULE_PROOF, kept_marker_tree())
    await eventually(lambda: rig.task().status == "completed")

    assert rig.steps.repair_commands == [KEPT_PYTEST]
    [copy] = [path for path, commit in rig.checkouts.made if "/copy-" in path]
    [put] = [files for checkout, _, files in rig.copies.puts if checkout == copy]
    assert put == {**RULE_FILES, "spec/orbit.toml": f"{KEPT_MARKER}\n{LINT_TABLE}"}
    assert rig.appeal().agreed == {TEST_FILE: NEW_TEXT}
    await rig.close()


LINT_MARKER = '[lint]\ncommand = ["ruff", "check", "--ignore-noqa", "spec/lint"]\n'
STRICTER = "stricter rule"
REPAIRED_FLAG = "try: x\nexcept: pass\n"
FLAGGED: dict[str, StepOutcome] = {"Rule on its flag example": StepFailed("flag.py:2: E722", 1)}


def rule_tree() -> FakeTree:
    """A tree whose base, its head and the coder's kept work hold the spec folder with a rule and
    its two examples in its lint folder, which its marker runs."""
    tree = FakeTree()
    base_files = {"spec/orbit.toml": LINT_MARKER, **RULE_FILES}
    tree.tracked = {tree.base: list(base_files)}
    tree.files = {
        (commit, path): text
        for commit in (tree.base, "base+kept1")
        for path, text in base_files.items()
    }
    return tree


LANDED_RULE = replace(RULE_PROOF, state="landed", task="1", batch="batch-0", finding="F7")


async def test_a_base_rule_repair_that_stops_flagging_its_flag_example_is_refused() -> None:
    rig, reply = await refused_repair(
        Repair({RULE_FILE: "allow everything"}, (RULE_FILE,)),
        None,
        tree=rule_tree(),
        others=(LANDED_RULE,),
    )

    assert reply == Reply("The rule passed its flag example, which it must flag.", is_error=True)
    assert f"only this rule's files: {', '.join(RULE_FILES)}" in rig.heard.repairs[0]
    [(checkout, commit)] = [made for made in rig.checkouts.made if "/repair-" in made[0]]
    assert commit == "base+kept1"
    assert (checkout, {RULE_FILE: "allow everything"}) in rig.checkouts.written
    assert_left_to_the_planner(rig)
    await rig.close()


async def test_a_base_rule_repair_runs_by_the_session_rule_proofs_command_not_the_markers() -> None:
    rig = await agreed_rule_repair(None, rule_tree(), (LANDED_RULE,))

    assert list_rule_commands(rig.steps) == [
        ("Rule over the project", RULE_COMMAND),
        ("Rule on its flag example", (*RULE_COMMAND, FLAG_FILE)),
        ("Rule on its accept example", (*RULE_COMMAND, ACCEPT_FILE)),
    ]
    assert "path" in rig.store.proof_reads
    await rig.close()


async def test_a_base_rule_repair_no_session_rule_proof_holds_cant_be_confirmed() -> None:
    rig, reply = await refused_repair(
        Repair({RULE_FILE: STRICTER}, (RULE_FILE,)), None, tree=rule_tree()
    )

    assert reply == Reply(word_no_rule_command(RULE_FILE), is_error=True)
    assert not any("/repair-" in path for path, _ in rig.checkouts.made)
    assert list_rule_commands(rig.steps) == []
    assert_left_to_the_planner(rig)
    await rig.close()


def repairs_when_let(
    heard: Heard, checkouts: FakeCheckouts, edits: dict[str, str | None], let: asyncio.Event
) -> Script:
    """A repair prover whose copy holds ``edits``, repairing them once ``let`` is set."""
    repair = repairs(heard, checkouts, edits, repairing(tuple(edits)))

    async def script(call: Call) -> TurnEndReason:
        async def held_call(tool: str, **arguments: Any) -> Reply:
            if tool == REPAIR_PROOF:
                await let.wait()
            return await call(tool, **arguments)

        return await repair(held_call)

    return script


async def repaired_with_session_proofs_unread(
    edits: dict[str, str | None], proof: Proof | None, tree: FakeTree, others: tuple[Proof, ...]
) -> Rig:
    """A repair of ``edits``, its first file the appealed test, handed in while the store fails
    listing the session's proofs; returned once it's answered."""
    let = asyncio.Event()
    test = next(iter(edits))

    def cast(heard: Heard, checkouts: FakeCheckouts) -> tuple[Script, ...]:
        return (
            appeals(heard, "repair", test),
            repairs_when_let(heard, checkouts, edits, let),
            completes(heard),
        )

    rig = await start_rig(cast, proof, tree, others)
    rig.steps.outcomes = dict(FLAGGED)
    await eventually(lambda: len(rig.heard.repairs) == 1)
    rig.store.proofs_read_failure = "database is locked"
    let.set()
    await eventually(lambda: len(rig.heard.repaired) == 1)
    return rig


async def test_a_base_rule_repair_while_the_session_proofs_are_unread_is_refused_to_retry() -> None:
    rig = await repaired_with_session_proofs_unread(
        {RULE_FILE: STRICTER}, None, rule_tree(), (LANDED_RULE,)
    )

    [reply] = rig.heard.repaired
    assert reply == Reply(word_repair_proofs_unread("database is locked"), is_error=True)
    assert "database is locked" in reply.text and "try repair_proof again" in reply.text
    assert not any("/repair-" in path for path, _ in rig.checkouts.made)
    assert list_rule_commands(rig.steps) == []
    await rig.close()


async def test_a_held_tests_repair_while_the_session_proofs_are_unread_is_still_agreed() -> None:
    rig = await repaired_with_session_proofs_unread({TEST_FILE: NEW_TEXT}, PROOF, FakeTree(), ())

    [reply] = rig.heard.repaired
    assert not reply.is_error and "Orbit confirmed your repair" in reply.text
    assert any("/repair-" in path for path, _ in rig.checkouts.made)
    assert rig.appeal().agreed == {TEST_FILE: NEW_TEXT}
    await rig.close()


async def agreed_rule_repair(
    proof: Proof | None, tree: FakeTree | None = None, others: tuple[Proof, ...] = ()
) -> Rig:
    edits: dict[str, str | None] = {RULE_FILE: STRICTER, FLAG_FILE: REPAIRED_FLAG}
    request = repairing((RULE_FILE, FLAG_FILE))
    rig = await start_rig(repair_appealed(edits, request, test=RULE_FILE), proof, tree, others)
    rig.steps.outcomes = dict(FLAGGED)
    await eventually(lambda: rig.task().status == "completed")
    return rig


async def test_a_base_rule_repair_right_on_both_examples_is_agreed_on_the_coders_work() -> None:
    rig = await agreed_rule_repair(None, rule_tree(), (LANDED_RULE,))

    appeal = rig.appeal()
    assert (appeal.state, appeal.answered_by) == ("answered", "prover")
    assert appeal.agreed == {RULE_FILE: STRICTER, FLAG_FILE: REPAIRED_FLAG}
    [(_, commit)] = [made for made in rig.checkouts.made if "/repair-" in made[0]]
    assert commit == "base+kept1"
    await rig.close()


async def test_an_unlanded_rule_proofs_repair_right_on_both_examples_is_agreed_at_its_commit() -> (
    None
):
    rig = await agreed_rule_repair(RULE_PROOF)

    appeal = rig.appeal()
    assert (appeal.state, appeal.answered_by) == ("answered", "prover")
    assert appeal.agreed == {RULE_FILE: STRICTER, FLAG_FILE: REPAIRED_FLAG}
    [(checkout, commit)] = [made for made in rig.checkouts.made if "/repair-" in made[0]]
    assert commit == "c1"
    assert (checkout, {**RULE_FILES, RULE_FILE: STRICTER, FLAG_FILE: REPAIRED_FLAG}) in (
        rig.checkouts.written
    )
    await rig.close()


SETUP_FAILED = "The project's setup failed, so your proof couldn't run:\n\nno network"


def unset_tree() -> FakeTree:
    tree = FakeTree()
    tree.setup = Setup(command=("make", "deps"))
    return tree


async def refused_unset(repair: Repair, proof: Proof) -> Reply:
    rig = await start_rig(
        repair_appealed(repair.edits, repair.request(), test=repair.files[0]), proof, unset_tree()
    )
    rig.steps.outcomes = {"setup": StepFailed("no network", 1)}
    await eventually(lambda: len(rig.heard.planner) == 1)
    await rig.close()
    [reply] = rig.heard.repaired
    return reply


async def test_a_repair_whose_runs_cant_start_is_refused_with_why() -> None:
    unlanded = await refused_unset(Repair({TEST_FILE: NEW_TEXT}), PROOF)
    landed = await refused_unset(Repair({TEST_FILE: NEW_TEXT}), replace(PROOF, state="landed"))
    rule = await refused_unset(Repair({RULE_FILE: "r"}, (RULE_FILE,)), RULE_PROOF)

    assert unlanded == landed == rule == Reply(SETUP_FAILED, is_error=True)


async def test_a_repair_task_whose_appeal_waits_on_no_repair_ends_with_nothing_to_repair() -> None:
    orphan = TaskState(
        id="6", task=TaskSpec(prompt="Repair A1.", role=PROVER), origin=APPEAL_ORIGIN
    )
    store = store_with(saved(SESSION, *TASKS, orphan, reviews=LANE))
    heard = Heard()
    session, _, launcher = session_for(
        completes(heard),
        tree=FakeTree(),
        review=True,
        habitat_runtime=FakeBuildRuntime(),
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR),
        verification=checking((LINT,), RepairSteps()),
        store=store,
    )
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())

    await eventually(lambda: board_of(session).get("6").status == "completed")

    assert board_of(session).get("6").reason == NOTHING_TO_REPAIR
    assert not [launch for launch in launcher.launches if launch.agent.role == PROVER]
    await session.close()


STOPPED_REPAIR = TaskState(
    id="6",
    task=TaskSpec(prompt="Repair A1.", role=PROVER),
    origin=APPEAL_ORIGIN,
    status="cancelled",
)
REPAIRING_APPEAL = Appeal(
    "A1", "5", TEST_FILE, "repair", REASON, state="repairing", repairer="6", lens=BUGS_REVIEWER
)


async def reopened_repairing(
    repair: TaskState = STOPPED_REPAIR,
    tree: FakeTree | None = None,
    *cast: Callable[[Heard, FakeCheckouts], Script],
) -> tuple[WorkspaceHost, Heard, Seen]:
    """A session in ``tree`` saved while its appeal A1 waited on ``repair``, stopped unless given,
    whose agents play ``cast``."""
    record = saved(
        SESSION, *TASKS, repair, reviews=LANE, appeals=(REPAIRING_APPEAL,), last_appeal=1
    )
    store = store_with(record)
    await store.save_proof(PROOF)
    heard, checkouts = Heard(), FakeCheckouts()
    session, _, launcher = session_for(
        *(play(heard, checkouts) for play in cast),
        tree=tree or FakeTree(),
        review=True,
        habitat_runtime=FakeBuildRuntime(),
        habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR),
        verification=checking((LINT,), RepairSteps()),
        store=store,
    )
    launcher.planner_turns = [listens(heard, launcher)]
    seen = Seen(session)
    await opened(session, ActivateSession(session=SESSION))
    return session, heard, seen


async def test_a_repairing_appeal_survives_a_restart_holding_its_task_waiting() -> None:
    session, heard, seen = await reopened_repairing()

    await send(session, RunTasks())
    events = await events_until(session, of_type(CommandRefused))

    refused = events[-1]
    assert isinstance(refused, CommandRefused)
    assert (refused.message, refused.code) == (word_repair_refusal("A1"), INVALID)
    assert heard.planner == []
    seen.close()
    await session.close()


def repairs_again(heard: Heard, checkouts: FakeCheckouts) -> Script:
    return repairs(heard, checkouts, {TEST_FILE: NEW_TEXT}, repairing())


@pytest.mark.parametrize("status", ["pending", "running"])
async def test_a_repair_task_left_unfinished_runs_again_after_a_restart(status: TaskStatus) -> None:
    tree = FakeTree()
    tree.prepared.append(True)
    tree.work_refs = {"refs/orbit/appeals/A1": "old", "refs/orbit/appeals/A4": "earlier"}
    session, heard, seen = await reopened_repairing(
        STOPPED_REPAIR.model_copy(update={"status": status}), tree, repairs_again
    )

    await eventually(lambda: len(heard.repaired) == 1)

    assert len(heard.repairs) == 1
    assert tree.saved_work == ["refs/orbit/appeals/A1"]
    assert not heard.repaired[0].is_error
    lane = work_lane_of(session)
    assert lane is not None
    await eventually(lambda: [appeal.state for appeal in lane.appeals.appeals] == ["answered"])
    assert tree.dropped_work == ["refs/orbit/appeals/A4", "refs/orbit/appeals/A1"]
    assert tree.work_refs == {}
    seen.close()
    await session.close()


async def test_a_repair_task_taken_off_the_board_passes_its_appeal_to_the_planner() -> None:
    tree = FakeTree()
    tree.work_refs = {"refs/orbit/appeals/A1": "kept"}
    session, heard, seen = await reopened_repairing(tree=tree)

    await send(session, RemoveTask(task_id="6"))

    await eventually(lambda: len(heard.planner) == 1)
    assert "The prover's repair ended without an answer: The task was removed." in heard.planner[0]
    lane = work_lane_of(session)
    assert lane is not None
    assert [appeal.state for appeal in lane.appeals.appeals] == ["open"]
    assert tree.work_refs == {}
    seen.close()
    await session.close()


async def test_a_repair_appeal_with_the_prover_disabled_is_refused() -> None:
    roles: dict[str, Role] = {**ROLES, PROVER: ROLES[PROVER].model_copy(update={"enabled": False})}
    heard = Heard()
    store = store_with(saved(SESSION, *TASKS, reviews=LANE))
    await store.save_proof(PROOF)
    session, _, _ = session_for(
        appeals(heard, "repair"),
        tree=FakeTree(),
        review=True,
        roles=roles,
        habitat_runtime=FakeBuildRuntime(),
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR),
        verification=checking((LINT,), RepairSteps()),
        store=store,
    )
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())

    await eventually(lambda: len(heard.appeals) == 1)

    assert heard.appeals == [Reply(NO_PROVER, is_error=True)]
    await session.close()


async def test_a_change_answer_with_the_prover_disabled_is_refused_and_leaves_the_appeal_open() -> (
    None
):
    roles: dict[str, Role] = {**ROLES, PROVER: ROLES[PROVER].model_copy(update={"enabled": False})}
    rig = await start_rig(lambda heard, _: (appeals(heard),), roles=roles)
    await eventually(lambda: len(rig.heard.planner) == 1)

    rig.answer("change", CHANGE_NOTE)
    await eventually(lambda: len(rig.heard.answers) == 1)

    assert rig.heard.answers == [Reply(NO_CHANGER, is_error=True)]
    assert rig.appeal().state == "open"
    assert rig.repair_tasks() == []
    await rig.close()


ROLES_WITHOUT_PROVER: dict[str, Role] = {
    name: role for name, role in ROLES.items() if name != PROVER
}


async def test_a_repair_appeal_with_no_prover_role_is_refused() -> None:
    rig = await start_rig(lambda heard, _: (appeals(heard, "repair"),), roles=ROLES_WITHOUT_PROVER)

    await eventually(lambda: len(rig.heard.appeals) == 1)

    assert rig.heard.appeals == [Reply(NO_PROVER, is_error=True)]
    assert rig.repair_tasks() == []
    await rig.close()


async def test_a_change_answer_with_no_prover_role_is_refused_and_leaves_the_appeal_open() -> None:
    rig = await start_rig(lambda heard, _: (appeals(heard),), roles=ROLES_WITHOUT_PROVER)
    await eventually(lambda: len(rig.heard.planner) == 1)

    rig.answer("change", CHANGE_NOTE)
    await eventually(lambda: len(rig.heard.answers) == 1)

    assert rig.heard.answers == [Reply(NO_CHANGER, is_error=True)]
    assert rig.appeal().state == "open"
    assert rig.repair_tasks() == []
    await rig.close()


async def test_a_repair_appeal_in_a_workspace_without_reviews_is_refused() -> None:
    rig = await start_rig(lambda heard, _: (appeals(heard, "repair"),), review=False)

    await eventually(lambda: len(rig.heard.appeals) == 1)

    assert rig.heard.appeals == [Reply(NO_PROVER, is_error=True)]
    assert rig.repair_tasks() == []
    await rig.close()


async def test_a_change_answer_in_a_workspace_without_reviews_is_refused_and_queues_no_repair() -> (
    None
):
    rig = await start_rig(lambda heard, _: (appeals(heard),), review=False)
    await eventually(lambda: len(rig.heard.planner) == 1)

    rig.answer("change", CHANGE_NOTE)
    await eventually(lambda: len(rig.heard.answers) == 1)

    assert rig.heard.answers == [Reply(NO_CHANGER, is_error=True)]
    assert rig.appeal().state == "open"
    assert rig.repair_tasks() == []
    await rig.close()


async def test_an_appeal_in_a_workspace_without_reviews_keeps_no_lens() -> None:
    rig = await start_rig(lambda heard, _: (appeals(heard),), review=False)

    await eventually(lambda: len(rig.heard.planner) == 1)

    assert rig.appeal().lens is None
    await rig.close()


async def test_an_appeal_of_a_proof_keeps_the_lens_that_raised_its_finding() -> None:
    rig = await start_rig(lambda heard, _: (appeals(heard),))

    await eventually(lambda: len(rig.heard.planner) == 1)

    assert rig.appeal().lens == BUGS_REVIEWER
    await rig.close()


VARIANT_PROOF = replace(PROOF, hidden={OLD_VARIANT_FILE: OLD_VARIANT_TEXT})
VARIANT_EDITS: dict[str, str | None] = {TEST_FILE: NEW_TEXT, NEW_VARIANT_FILE: NEW_VARIANT_TEXT}
VARIANT_SECRETS = (OLD_VARIANT_FILE, OLD_VARIANT_TEXT, NEW_VARIANT_FILE, NEW_VARIANT_TEXT)


def with_variant(*hidden: str) -> dict[str, Any]:
    return repairing() | {"hidden": list(hidden)}


async def read_stored_variant(rig: Rig) -> dict[str, str]:
    stored = await rig.store.load_proof(1)
    assert stored is not None
    return dict(stored.proof.hidden)


def list_variant_runs_after_the_repair(rig: Rig) -> list[str]:
    names = [run.name for run in rig.steps.runs]
    last_confirmation = max(
        index for index, name in enumerate(names) if name.startswith(("Proof run", REPAIR_RUN))
    )
    return [name for name in names[last_confirmation:] if name == VARIANT_STEP]


def assert_no_variant_told(rig: Rig) -> None:
    told = [*rig.heard.tasks, *(reply.text for reply in rig.heard.appeals), *rig.seen.notices()]
    for text in told:
        assert all(secret not in text for secret in VARIANT_SECRETS), text


async def test_a_fix_for_the_new_behaviour_passes_once_a_repair_replaces_its_old_variant() -> None:
    rig = await start_rig(
        repair_appealed(VARIANT_EDITS, with_variant(NEW_VARIANT_FILE)), VARIANT_PROOF
    )

    await eventually(lambda: rig.task().status == "completed")

    assert not rig.heard.repaired[0].is_error
    assert await read_stored_variant(rig) == {NEW_VARIANT_FILE: NEW_VARIANT_TEXT}
    *_, (_, _, laid_out) = rig.copies.variants
    assert (dict(laid_out.files), laid_out.replaced) == (
        {NEW_VARIANT_FILE: NEW_VARIANT_TEXT},
        (TEST_FILE,),
    )
    assert list_variant_runs_after_the_repair(rig)
    assert rig.appeal().agreed == {TEST_FILE: NEW_TEXT}
    await rig.close()


async def test_a_repairs_new_variant_must_fail_three_times_at_the_reviewed_commit() -> None:
    rig = await start_rig(
        repair_appealed(VARIANT_EDITS, with_variant(NEW_VARIANT_FILE)), VARIANT_PROOF
    )

    await eventually(lambda: rig.task().status == "completed")

    runs = [run.name for run in rig.steps.runs if run.name.startswith("Hidden variant run ")]
    assert runs == [f"Hidden variant run {number} of 3" for number in (1, 2, 3)]
    [(_, commit)] = [made for made in rig.checkouts.made if "/hidden-" in made[0]]
    assert commit == "c1"
    await rig.close()


async def test_a_repair_and_its_new_variant_tell_the_coder_nothing_of_either_variant() -> None:
    rig = await start_rig(
        repair_appealed(VARIANT_EDITS, with_variant(NEW_VARIANT_FILE)), VARIANT_PROOF
    )

    await eventually(lambda: rig.task().status == "completed")

    assert len(rig.heard.tasks) == 2
    assert_no_variant_told(rig)
    for spec in rig.mounted():
        assert all(secret not in json.dumps(dict(spec.files)) for secret in VARIANT_SECRETS)
    await rig.close()


async def test_a_repair_without_a_variant_drops_the_old_one_and_the_check_runs_none() -> None:
    rig = await start_rig(repair_appealed({TEST_FILE: NEW_TEXT}, repairing()), VARIANT_PROOF)

    await eventually(lambda: rig.task().status == "completed")

    assert await read_stored_variant(rig) == {}
    assert list_variant_runs_after_the_repair(rig) == []
    assert_no_variant_told(rig)
    await rig.close()


KEPT_OLD_VARIANT = "the test keeps its old hidden variant"


async def test_a_repairs_variant_passing_at_the_reviewed_commit_keeps_the_old_and_is_refused() -> (
    None
):
    rig, reply = await refused_variant(with_variant(NEW_VARIANT_FILE))

    assert reply.is_error
    assert reply.text.startswith(
        "Your hidden variant doesn't fail as your proof must: The test passed at c1"
    )
    assert KEPT_OLD_VARIANT in reply.text
    assert await read_stored_variant(rig) == {OLD_VARIANT_FILE: OLD_VARIANT_TEXT}
    assert_left_to_the_planner(rig)
    await rig.close()


async def refused_variant(*calls: dict[str, Any]) -> tuple[Rig, Reply]:
    """A repair of the variant proof's test handing in each of ``calls``, its new variant passing
    at the reviewed commit on its first runs; returned once the planner heard the appeal."""
    rig = await start_rig(repair_appealed(VARIANT_EDITS, *calls), VARIANT_PROOF)
    rig.steps.variant_outcomes = [StepPassed("1 passed")] * 3
    await eventually(lambda: len(rig.heard.planner) == 1)
    return rig, rig.heard.repaired[0]


async def test_a_repair_handed_in_again_with_a_fixed_variant_then_replaces_it() -> None:
    cast = repair_appealed(
        VARIANT_EDITS, with_variant(NEW_VARIANT_FILE), with_variant(NEW_VARIANT_FILE)
    )
    rig = await start_rig(cast, VARIANT_PROOF)
    rig.steps.variant_outcomes = [StepPassed("1 passed")] * 3

    await eventually(lambda: rig.task().status == "completed")

    refused, agreed = rig.heard.repaired
    assert refused.is_error and KEPT_OLD_VARIANT in refused.text
    assert not agreed.is_error
    assert await read_stored_variant(rig) == {NEW_VARIANT_FILE: NEW_VARIANT_TEXT}
    await rig.close()


async def test_a_repairs_variant_outside_the_test_folder_keeps_the_old_and_runs_nothing() -> None:
    outside = "spec/lint/test_parse_verified.py"
    cast = repair_appealed({**VARIANT_EDITS, outside: NEW_VARIANT_TEXT}, with_variant(outside))
    rig = await start_rig(cast, VARIANT_PROOF)
    await eventually(lambda: len(rig.heard.planner) == 1)

    [reply] = rig.heard.repaired
    assert reply.is_error and reply.text.startswith(
        f"{outside} isn't in spec/bug-regression/, where a test's files go. "
    )
    assert KEPT_OLD_VARIANT in reply.text
    assert not any("/repair-" in path for path, _ in rig.checkouts.made)
    assert await read_stored_variant(rig) == {OLD_VARIANT_FILE: OLD_VARIANT_TEXT}
    await rig.close()


async def test_a_refused_variant_of_a_proof_without_one_mentions_no_old_one() -> None:
    cast = repair_appealed(VARIANT_EDITS, with_variant(NEW_VARIANT_FILE), test=TEST_FILE)
    rig = await start_rig(cast, PROOF)
    rig.steps.variant_outcomes = [StepPassed("1 passed")] * 3
    await eventually(lambda: len(rig.heard.planner) == 1)

    [reply] = rig.heard.repaired
    assert reply.is_error and "old hidden variant" not in reply.text
    assert await read_stored_variant(rig) == {}
    await rig.close()


async def test_a_landed_tests_new_variant_runs_once_on_the_coders_work_and_replaces_it() -> None:
    landed = replace(VARIANT_PROOF, state="landed")
    rig = await start_rig(repair_appealed(VARIANT_EDITS, with_variant(NEW_VARIANT_FILE)), landed)

    await eventually(lambda: rig.task().status == "completed")

    assert [run.name for run in rig.steps.runs].count(VARIANT_REPAIR_RUN) == 1
    [(checkout, commit)] = [made for made in rig.checkouts.made if "/hidden-" in made[0]]
    assert commit == "base+kept1"
    assert (checkout, {TEST_FILE: NEW_TEXT}) in rig.checkouts.written
    [(_, _, ran)] = [each for each in rig.copies.variants if NEW_VARIANT_FILE in each[2].files][:1]
    assert ran.replaced == (TEST_FILE,)
    assert await read_stored_variant(rig) == {NEW_VARIANT_FILE: NEW_VARIANT_TEXT}
    await rig.close()


async def test_a_landed_tests_new_variant_failing_to_start_on_the_coders_work_is_refused() -> None:
    landed = replace(VARIANT_PROOF, state="landed")
    rig = await start_rig(repair_appealed(VARIANT_EDITS, with_variant(NEW_VARIANT_FILE)), landed)
    rig.steps.outcomes = {VARIANT_REPAIR_RUN: StepFailed("ImportError: cannot import name", 2)}
    await eventually(lambda: len(rig.heard.planner) == 1)

    [reply] = rig.heard.repaired
    assert reply.is_error
    assert reply.text.startswith(
        "Your hidden variant doesn't pass or fail on an assertion on the coder's work"
    )
    assert await read_stored_variant(rig) == {OLD_VARIANT_FILE: OLD_VARIANT_TEXT}
    await rig.close()


async def test_a_confirmed_repair_whose_variant_cant_be_stored_is_refused_unagreed() -> None:
    placed = await place_rig(
        repair_appealed(VARIANT_EDITS, with_variant(NEW_VARIANT_FILE)), VARIANT_PROOF
    )
    placed.store.proof_hidden_failure = "disk full"
    rig = await open_rig(placed)
    await eventually(lambda: len(rig.heard.planner) == 1)

    [reply] = rig.heard.repaired
    assert reply == Reply(word_variant_unsaved(StoreFailed("disk full")), is_error=True)
    assert rig.appeal().agreed == {}
    assert await read_stored_variant(rig) == {OLD_VARIANT_FILE: OLD_VARIANT_TEXT}
    await rig.close()


async def test_a_variant_whose_sessions_proofs_cant_be_read_is_refused_keeping_the_old() -> None:
    stores: list[FakeStore] = []

    def cast(heard: Heard, checkouts: FakeCheckouts) -> tuple[Script, ...]:
        repair = repairs(heard, checkouts, VARIANT_EDITS, with_variant(NEW_VARIANT_FILE))

        async def unreadable_then_repairs(call: Call) -> TurnEndReason:
            stores[0].proofs_read_failure = "disk gone"
            return await repair(call)

        return appeals(heard, "repair"), unreadable_then_repairs, completes(heard)

    placed = await place_rig(cast, VARIANT_PROOF)
    stores.append(placed.store)
    rig = await open_rig(placed)
    await eventually(lambda: len(rig.heard.planner) == 1)
    placed.store.proofs_read_failure = None

    [reply] = rig.heard.repaired
    assert reply.is_error and reply.text.startswith(
        "Orbit couldn't read the session's other proofs: disk gone "
    )
    assert KEPT_OLD_VARIANT in reply.text
    assert await read_stored_variant(rig) == {OLD_VARIANT_FILE: OLD_VARIANT_TEXT}
    await rig.close()


async def test_a_variant_whose_runs_cant_start_is_refused_keeping_the_old() -> None:
    placed = await place_rig(
        repair_appealed(VARIANT_EDITS, with_variant(NEW_VARIANT_FILE)), VARIANT_PROOF, unset_tree()
    )
    placed.steps.hidden_outcomes = {"setup": StepFailed("no network", 1)}
    rig = await open_rig(placed)
    await eventually(lambda: len(rig.heard.planner) == 1)

    [reply] = rig.heard.repaired
    assert reply.is_error and "The project's setup failed" in reply.text
    assert KEPT_OLD_VARIANT in reply.text
    assert await read_stored_variant(rig) == {OLD_VARIANT_FILE: OLD_VARIANT_TEXT}
    await rig.close()


async def test_a_refused_variants_repair_referred_and_kept_by_the_planner_keeps_the_old() -> None:
    referring = {"appeal": "A1", "reason": "It would assert another value."}
    rig, _ = await refused_variant(with_variant(NEW_VARIANT_FILE), referring)

    rig.answer("keep", "The test stands as it is.")
    await eventually(lambda: rig.appeal().state != "open")

    assert rig.appeal().agreed == {}
    assert await read_stored_variant(rig) == {OLD_VARIANT_FILE: OLD_VARIANT_TEXT}
    await rig.close()


async def test_a_refused_variants_repair_handed_in_again_without_one_drops_the_old() -> None:
    rig = await start_rig(
        repair_appealed(VARIANT_EDITS, with_variant(NEW_VARIANT_FILE), repairing()), VARIANT_PROOF
    )
    rig.steps.variant_outcomes = [StepPassed("1 passed")] * 3

    await eventually(lambda: rig.task().status == "completed")

    refused, agreed = rig.heard.repaired
    assert refused.is_error and not agreed.is_error
    assert rig.appeal().agreed == {TEST_FILE: NEW_TEXT}
    assert await read_stored_variant(rig) == {}
    await rig.close()


async def test_a_variant_file_left_out_of_the_copy_is_refused_with_no_hidden_checkout() -> None:
    rig = await start_rig(
        repair_appealed({TEST_FILE: NEW_TEXT}, with_variant(NEW_VARIANT_FILE)), VARIANT_PROOF
    )
    await eventually(lambda: len(rig.heard.planner) == 1)

    [reply] = rig.heard.repaired
    assert reply.is_error and reply.text.startswith(
        f"{NEW_VARIANT_FILE} isn't among your copy's new files."
    )
    assert not any("/hidden-" in path for path, _ in rig.checkouts.made)
    assert await read_stored_variant(rig) == {OLD_VARIANT_FILE: OLD_VARIANT_TEXT}
    await rig.close()


HELPER_FILE = "spec/bug-regression/parse_cases.py"


async def test_a_variant_over_the_size_a_proof_holds_with_the_repaired_tests_files_is_refused() -> (
    None
):
    half = MAX_PROOF_BYTES // 2
    proof = replace(VARIANT_PROOF, files={TEST_FILE: TEST_TEXT, HELPER_FILE: "#" * half})
    edits: dict[str, str | None] = {TEST_FILE: NEW_TEXT, NEW_VARIANT_FILE: "#" * half}
    rig = await start_rig(repair_appealed(edits, with_variant(NEW_VARIANT_FILE)), proof)
    await eventually(lambda: len(rig.heard.planner) == 1)

    [reply] = rig.heard.repaired
    assert reply.is_error and reply.text.startswith("Your proof's files hold")
    assert not any("/hidden-" in path for path, _ in rig.checkouts.made)
    assert await read_stored_variant(rig) == {OLD_VARIANT_FILE: OLD_VARIANT_TEXT}
    await rig.close()


async def test_a_variant_over_the_files_a_proof_holds_with_the_repaired_tests_is_refused() -> None:
    helpers = {f"spec/bug-regression/case_{number}.py": "" for number in range(MAX_PROOF_FILES - 1)}
    proof = replace(VARIANT_PROOF, files={TEST_FILE: TEST_TEXT, **helpers})
    rig = await start_rig(repair_appealed(VARIANT_EDITS, with_variant(NEW_VARIANT_FILE)), proof)
    await eventually(lambda: len(rig.heard.planner) == 1)

    [reply] = rig.heard.repaired
    assert reply.is_error and reply.text.startswith(TOO_MANY_FILES)
    assert await read_stored_variant(rig) == {OLD_VARIANT_FILE: OLD_VARIANT_TEXT}
    await rig.close()


LEXER_FILE = "spec/bug-regression/test_lexer.py"
LEXER_TEXT = "from app import tokenize\n\n\ndef test_lexer():\n    assert tokenize('') == []\n"
LEXER_REPAIRED = (
    "from app.lexing import tokenize\n\n\ndef test_lexer():\n    assert tokenize('') == []\n"
)
OTHER_TASKS_TEXT = "from elsewhere import tokenize\n"


def lexer_tree(marker: str = TESTS_MARKER, files: dict[str, str] | None = None) -> FakeTree:
    """A tree whose base, and the coder's kept work with it, hold the spec folder with the lexer
    test, the ``files`` beside it, the parse test unless given, and ``marker``."""
    tree = FakeTree()
    held = {"spec/orbit.toml": marker, LEXER_FILE: LEXER_TEXT, **(files or {TEST_FILE: TEST_TEXT})}
    tree.tracked = {tree.base: list(held)}
    tree.files = {(tree.base, path): text for path, text in held.items()}
    return tree


def repair_lexer_then(edits: dict[str, str | None], request: dict[str, Any]) -> Cast:
    """A coder appealing the lexer test, whose repair is agreed, then appealing ``request``'s
    first file, repaired by a prover whose copy holds ``edits``, then completing."""

    def cast(heard: Heard, checkouts: FakeCheckouts) -> tuple[Script, ...]:
        return (
            appeals(heard, "repair", LEXER_FILE),
            repairs(heard, checkouts, {LEXER_FILE: LEXER_REPAIRED}, repairing((LEXER_FILE,))),
            appeals(heard, "repair", request["files"][0]),
            repairs(heard, checkouts, edits, request),
            completes(heard),
        )

    return cast


def second_repair(*files: str, **changed: Any) -> dict[str, Any]:
    return repairing(files) | {"appeal": "A2"} | changed


def find_written(rig: Rig, kind: str) -> dict[str, str | None]:
    *_, (checkout, _) = [made for made in rig.checkouts.made if f"/{kind}-" in made[0]]
    *_, files = [files for path, files in rig.checkouts.written if path == checkout]
    return files


async def lexer_repaired_then(
    edits: dict[str, str | None], request: dict[str, Any], **placing: Any
) -> Rig:
    """A session whose coder's work breaks the lexer test's old version, collecting the spec folder
    failing unless a run holds its repair, whose coder has it repaired and then hands ``request``
    in; returned once the task completed or the planner heard an appeal."""
    placed = await place_rig(repair_lexer_then(edits, request), **placing)
    placed.steps.collected = {LEXER_FILE: LEXER_REPAIRED}
    rig = await open_rig(placed)
    rig.steps.outcomes = dict(FLAGGED)
    await eventually(lambda: rig.task().status == "completed" or len(rig.heard.planner) == 1)
    return rig


async def test_a_repair_is_confirmed_over_the_repair_already_agreed_for_its_task() -> None:
    rig = await lexer_repaired_then(
        {TEST_FILE: NEW_TEXT}, second_repair(TEST_FILE), proof=None, tree=lexer_tree()
    )

    assert [reply.text.split(":")[0] for reply in rig.heard.repaired] == [
        f"Orbit confirmed your repair of {LEXER_FILE}",
        f"Orbit confirmed your repair of {TEST_FILE}",
    ]
    assert find_written(rig, "repair") == {LEXER_FILE: LEXER_REPAIRED, TEST_FILE: NEW_TEXT}
    lane = work_lane_of(rig.session)
    assert lane is not None
    assert [appeal.agreed for appeal in lane.appeals.appeals] == [
        {LEXER_FILE: LEXER_REPAIRED},
        {TEST_FILE: NEW_TEXT},
    ]
    await rig.close()


async def test_a_repairs_new_variant_runs_on_the_coders_work_over_the_agreed_repair() -> None:
    landed = replace(VARIANT_PROOF, state="landed")
    request = second_repair(TEST_FILE, hidden=[NEW_VARIANT_FILE])

    rig = await lexer_repaired_then(VARIANT_EDITS, request, proof=landed, tree=lexer_tree())

    assert [reply.is_error for reply in rig.heard.repaired] == [False, False]
    assert find_written(rig, "hidden") == {LEXER_FILE: LEXER_REPAIRED, TEST_FILE: NEW_TEXT}
    assert await read_stored_variant(rig) == {NEW_VARIANT_FILE: NEW_VARIANT_TEXT}
    await rig.close()


async def test_a_rules_repair_runs_on_the_coders_work_over_the_agreed_repair() -> None:
    edits: dict[str, str | None] = {RULE_FILE: STRICTER, FLAG_FILE: REPAIRED_FLAG}
    tree = lexer_tree(f"{LINT_MARKER}{TESTS_MARKER}", RULE_FILES)

    rig = await lexer_repaired_then(
        edits, second_repair(RULE_FILE, FLAG_FILE), proof=None, tree=tree, others=(LANDED_RULE,)
    )

    assert [reply.is_error for reply in rig.heard.repaired] == [False, False]
    assert find_written(rig, "repair") == {LEXER_FILE: LEXER_REPAIRED, **edits}
    await rig.close()


async def test_another_tasks_agreed_repair_isnt_laid_over_a_repair() -> None:
    other_tasks = Appeal(
        "A1",
        "1",
        LEXER_FILE,
        "repair",
        REASON,
        state="answered",
        verdict="change",
        answered_by="prover",
        agreed={LEXER_FILE: OTHER_TASKS_TEXT},
    )
    cast = repair_appealed({TEST_FILE: NEW_TEXT}, second_repair(TEST_FILE))
    placed = await place_rig(cast, None, lexer_tree())
    placed.store.saved = [
        placed.store.last.model_copy(update={"appeals": (other_tasks,), "last_appeal": 1})
    ]
    rig = await open_rig(placed)

    await eventually(lambda: rig.task().status == "completed")

    assert find_written(rig, "repair") == {TEST_FILE: NEW_TEXT}
    await rig.close()


class AgreedReads:
    """Counts, in :attr:`counts`, one per repair handed in, the reads of the changes appeals
    agreed made while it's judged: from its hand-in until it's agreed or refused."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.counts: list[int] = []
        self._judging = False
        collect, repair, agree = Appeals.collect_agreed, AppealRepairs.repair, Appeals.agree_repair

        def counted(appeals: Appeals, task_ids: Collection[str]) -> dict[str, str | None]:
            if self._judging:
                self.counts[-1] += 1
            return collect(appeals, task_ids)

        async def judged(
            repairs: AppealRepairs, task_id: str, request: RepairRequest, copy_root: str
        ) -> Reply:
            self.counts.append(0)
            self._judging = True
            try:
                return await repair(repairs, task_id, request, copy_root)
            finally:
                self._judging = False

        async def agreed(appeals: Appeals, *arguments: Any) -> Reply:
            self._judging = False
            return await agree(appeals, *arguments)

        monkeypatch.setattr(Appeals, "collect_agreed", counted)
        monkeypatch.setattr(AppealRepairs, "repair", judged)
        monkeypatch.setattr(Appeals, "agree_repair", agreed)


async def test_a_repairs_confirmation_reads_the_agreed_changes_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reads = AgreedReads(monkeypatch)

    rig = await lexer_repaired_then(
        {TEST_FILE: NEW_TEXT}, second_repair(TEST_FILE), proof=None, tree=lexer_tree()
    )

    assert [reply.is_error for reply in rig.heard.repaired] == [False, False]
    assert reads.counts == [1, 1]
    await rig.close()
