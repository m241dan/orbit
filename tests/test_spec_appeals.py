import asyncio
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.appeals import (
    APPEAL_DROPPED_NOTE,
    NO_PLANNER,
    NOTHING_LEFT,
    NOTHING_TO_APPEAL,
    word_answered_already,
    word_appeal_refusal,
    word_appeal_waiting,
    word_appealed_again,
    word_not_spec_test,
    word_task_gone,
    word_unknown_appeal,
)
from orbit.agent.domain.proofs import Proof, list_spec_candidates, word_carried_proofs_unread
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
from orbit.agent.domain.scenario_judging import word_scenario_fix
from orbit.agent.domain.scenarios import StoredScenario
from orbit.agent.domain.tools import ANSWER_APPEAL, APPEAL_SPEC
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.protocol import (
    BUGS_REVIEWER,
    CODER,
    INVALID,
    OTHER_KIND,
    PLANNER,
    SCENARIO_FIX_ORIGIN,
    ActivateSession,
    AddTask,
    CommandAccepted,
    CommandRefused,
    EditTask,
    RemoveTask,
    RetireScenarios,
    RunTasks,
    TaskSpec,
    TaskState,
    TurnEndReason,
)
from tests.agent_fakes import (
    LINT,
    ROLES,
    Call,
    FakeStore,
    FakeTree,
    Script,
    ScriptedLauncher,
    board_of,
    checking,
    events_until,
    lane_of,
    of_type,
    plan,
    send,
    session_for,
    work_lane_of,
)
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.habitat_path import LOCAL_MIRROR
from tests.merge_hold_helpers import Seen
from tests.scenario_helpers import SCENARIO as LATE_LOGIN
from tests.session_builders import opened, saved, store_with
from tests.waiting import eventually

SESSION = "auth"
TEST_FILE = "spec/bug-regression/test_parse.py"
TEST_TEXT = "def test_parse():\n    assert parse('') == 3\n"
REASON = "The task makes parse('') raise, as the plan says."
PROOF = Proof(
    session_id=SESSION,
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={TEST_FILE: TEST_TEXT},
    command=("uv", "run", "pytest", TEST_FILE),
    place=None,
    note="Why.",
    output="1 failed",
    at=datetime(2026, 3, 14, tzinfo=UTC),
    task="5",
)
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
KEEP_NOTE = "The plan keeps parse('') returning 3."
REMOVE_NOTE = "The plan makes parse('') raise now."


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


@dataclass
class Heard:
    """What the coders and the planner were told: each coder's task, each reply to an appeal or
    an answer, and each planner prompt."""

    tasks: list[str] = field(default_factory=list)
    appeals: list[Reply] = field(default_factory=list)
    answers: list[Reply] = field(default_factory=list)
    planner: list[str] = field(default_factory=list)


def appeals(heard: Heard, **changed: Any) -> Script:
    async def script(call: Call) -> TurnEndReason:
        heard.tasks.append((await call("get_task")).text)
        arguments = {"test": TEST_FILE, "kind": "behaviour", "reason": REASON} | changed
        heard.appeals.append(await call(APPEAL_SPEC, **arguments))
        return "completed"

    return script


def completes(heard: Heard) -> Script:
    async def script(call: Call) -> TurnEndReason:
        heard.tasks.append((await call("get_task")).text)
        await call("complete_task", summary="Fixed")
        return "completed"

    return script


def answers(
    heard: Heard, launcher: ScriptedLauncher, gate: asyncio.Event, given: list[dict[str, Any]]
) -> Script:
    async def script(call: Call) -> TurnEndReason:
        [*_, launch] = [each for each in launcher.launches if each.agent.role == PLANNER]
        heard.planner.append(launch.prompt)
        await gate.wait()
        for arguments in given:
            heard.answers.append(await call(ANSWER_APPEAL, **arguments))
        return "completed"

    return script


def answering(verdict: str, note: str = KEEP_NOTE, appeal: str = "A1") -> dict[str, Any]:
    return {"appeal": appeal, "verdict": verdict, "note": note}


@dataclass
class Rig:
    session: WorkspaceHost
    launcher: ScriptedLauncher
    tree: FakeTree
    seen: Seen
    heard: Heard
    gate: asyncio.Event
    given: list[dict[str, Any]]
    store: Any

    def task(self) -> TaskState:
        return board_of(self.session).get("5")

    def answer(self, *given: dict[str, Any]) -> None:
        self.given.extend(given)
        self.gate.set()

    async def close(self) -> None:
        self.seen.close()
        await self.session.close()


async def appealed_rig(
    *coders: Script, heard: Heard, store: FakeStore | None = None, **options: Any
) -> Rig:
    """A session over ``store``, by default holding :data:`TASKS`, whose task 5 carries
    :data:`PROOF`, failing at first so its coder runs, whose coders play ``coders``; returned
    once its first coder's appeal waits on the planner, who hears it in a turn held until
    :meth:`Rig.answer`."""
    store = store or store_with(saved(SESSION, *TASKS, reviews=LANE))
    await store.save_proof(PROOF)
    tree = FakeTree()
    tree.since["c1"] = ["Add feature 1"]
    session, _, launcher = session_for(
        *coders,
        tree=tree,
        review=True,
        habitat_runtime=FakeBuildRuntime(),
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR),
        verification=checking((LINT,), FailingOnce(PROOF_STEP)),
        store=store,
        **options,
    )
    gate, given = asyncio.Event(), list[dict[str, Any]]()
    launcher.planner_turns = [answers(heard, launcher, gate, given)]
    seen = Seen(session)
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    rig = Rig(session, launcher, tree, seen, heard, gate, given, store)
    await eventually(lambda: len(heard.appeals) == 1)
    return rig


async def waiting_rig(*later: Script, heard: Heard, **options: Any) -> Rig:
    rig = await appealed_rig(appeals(heard), *later, heard=heard, **options)
    await eventually(lambda: len(rig.heard.planner) == 1)
    await eventually(lambda: rig.task().reason == word_appeal_waiting("A1"))
    return rig


async def test_a_coder_appealing_its_proofs_test_ends_waiting_and_tells_the_planner_once() -> None:
    heard = Heard()
    rig = await waiting_rig(heard=heard)

    assert not heard.appeals[0].is_error
    assert "appeal A1" in heard.appeals[0].text
    task = rig.task()
    assert (task.status, task.reason) == ("pending", word_appeal_waiting("A1"))
    [message] = heard.planner
    for said in ("appeal A1", "Task 5", TEST_FILE, TEST_TEXT, REASON, "answer_appeal"):
        assert said in message
    lane = work_lane_of(rig.session)
    assert lane is not None
    [appeal] = lane.appeals.appeals
    assert (appeal.id, appeal.task, appeal.test, appeal.state) == ("A1", "5", TEST_FILE, "open")
    await rig.close()


async def test_a_waiting_appeal_refuses_the_users_run() -> None:
    heard = Heard()
    rig = await waiting_rig(completes(heard), heard=heard)

    await send(rig.session, RunTasks())
    events = await events_until(rig.session, of_type(CommandRefused))

    refused = events[-1]
    assert isinstance(refused, CommandRefused)
    assert (refused.message, refused.code) == (word_appeal_refusal("A1"), INVALID)
    assert not any(isinstance(event, CommandAccepted) for event in events)
    assert len(heard.tasks) == 1
    assert rig.task().status == "pending"
    await rig.close()


async def test_an_appeal_kept_starts_a_new_agent_on_the_kept_work_with_the_note() -> None:
    heard = Heard()
    rig = await waiting_rig(completes(heard), heard=heard)

    rig.answer(answering("keep"))
    await eventually(lambda: rig.task().status == "completed")

    assert not heard.answers[0].is_error
    brief = (
        f"Appeal A1 of {TEST_FILE} was answered keep by the planner: {KEEP_NOTE.rstrip('.')}."
        " Your code must meet the test."
    )
    assert brief in heard.tasks[1]
    assert rig.tree.prepared[-1] is True
    lane = work_lane_of(rig.session)
    assert lane is not None
    [appeal] = lane.appeals.appeals
    assert (appeal.state, appeal.verdict, appeal.answered_by) == ("answered", "keep", "planner")
    await rig.close()


async def test_an_answer_carries_on_the_appealing_task_before_a_task_queued_ahead_of_it() -> None:
    heard = Heard()
    rig = await waiting_rig(completes(heard), completes(heard), heard=heard)
    await send(rig.session, EditTask(task_id="1", task=TaskSpec(prompt="Make it smaller.")))
    await eventually(lambda: board_of(rig.session).get("1").status == "pending")

    rig.answer(answering("keep"))

    await eventually(lambda: board_of(rig.session).get("1").status == "completed")
    assert heard.tasks[1].startswith("Fix the crash.")
    assert heard.tasks[2].startswith("Make it smaller.")
    await rig.close()


async def test_an_appeal_removing_the_only_unlanded_proof_ends_the_task_with_nothing_left() -> None:
    heard = Heard()
    rig = await waiting_rig(heard=heard)
    rig.tree.holding = False

    rig.answer(answering("remove", REMOVE_NOTE))
    await eventually(lambda: rig.task().status == "completed")

    assert (rig.task().reason, len(heard.tasks)) == (NOTHING_LEFT, 1)
    assert [proof.state for proof in rig.store.finding_proofs.values()] == ["retired"]
    [finding] = board_of(rig.session).get("2").findings
    assert (finding.outcome, finding.reason) == (
        "dismissed",
        f"Removed on appeal A1: {REMOVE_NOTE}",
    )
    notice = (
        f"{TEST_FILE} was removed on appeal A1, agreed by the planner: {REMOVE_NOTE.rstrip('.')}."
    )
    await eventually(lambda: notice in rig.seen.notices())
    await rig.close()


async def test_a_removal_leaving_changes_runs_a_new_agent_without_the_proof() -> None:
    heard = Heard()
    rig = await waiting_rig(completes(heard), heard=heard)

    rig.answer(answering("remove", REMOVE_NOTE))
    await eventually(lambda: rig.task().status == "completed")

    carried = f"- F1 (test): {TEST_FILE}"
    assert carried in heard.tasks[0]
    assert carried not in heard.tasks[1]
    assert "The test is removed" in heard.tasks[1]
    assert [proof.state for proof in rig.store.finding_proofs.values()] == ["retired"]
    await rig.close()


async def test_answers_to_an_unknown_or_answered_appeal_or_without_a_note_are_refused() -> None:
    heard = Heard()
    rig = await waiting_rig(completes(heard), heard=heard)

    rig.answer(
        answering("keep", appeal="A7"),
        answering("keep", note=" "),
        answering("keep"),
        answering("remove", REMOVE_NOTE),
    )
    await eventually(lambda: rig.task().status == "completed")

    unknown, unnoted, kept, again = heard.answers
    assert (unknown.text, unknown.is_error) == (word_unknown_appeal("A7"), True)
    assert unnoted.is_error and "note" in unnoted.text
    assert not kept.is_error
    assert (again.text, again.is_error) == (word_answered_already("A1"), True)
    assert [proof.state for proof in rig.store.finding_proofs.values()] == ["landed"]
    await rig.close()


def list_dismissed(rig: Rig) -> list[str]:
    groups = lane_of(rig.session).snapshot().groups.values()
    held = [finding for group in groups for finding in group.findings]
    shown = list(board_of(rig.session).get("2").findings)
    return [finding.id for finding in held + shown if finding.outcome == "dismissed"]


def proof_states(rig: Rig) -> list[str]:
    return [proof.state for proof in rig.store.finding_proofs.values()]


def open_appeals(rig: Rig) -> list[str]:
    lane = work_lane_of(rig.session)
    assert lane is not None
    return [appeal.id for appeal in lane.appeals.appeals if appeal.state == "open"]


async def test_a_removal_whose_proofs_cant_be_read_leaves_the_appeal_open_and_the_run_waiting() -> (
    None
):
    heard = Heard()
    rig = await waiting_rig(completes(heard), heard=heard)
    rig.store.proof_task_read_failure = "database is locked"

    rig.answer(answering("remove", REMOVE_NOTE))
    await eventually(lambda: len(heard.answers) == 1)

    assert heard.answers[0] == Reply(
        f"Orbit couldn't remove {TEST_FILE}, so appeal A1 stays open:"
        f" {word_carried_proofs_unread('5', 'database is locked')}",
        is_error=True,
    )
    assert open_appeals(rig) == ["A1"]
    assert not any("removed on appeal" in notice for notice in rig.seen.notices())
    assert (len(heard.tasks), rig.task().reason) == (1, word_appeal_waiting("A1"))
    assert proof_states(rig) == ["confirmed"]
    assert list_dismissed(rig) == []
    await rig.close()


async def test_a_removal_failing_to_retire_then_kept_leaves_the_finding_filed() -> None:
    heard = Heard()
    rig = await waiting_rig(heard=heard)
    rig.store.proof_state_failure = "disk full"

    rig.answer(answering("remove", REMOVE_NOTE), answering("keep"))
    await eventually(lambda: len(heard.answers) == 2)

    removed, kept = heard.answers
    assert removed.is_error
    assert not kept.is_error
    assert list_dismissed(rig) == []
    assert proof_states(rig) == ["confirmed"]
    await rig.close()


async def test_an_answer_to_the_appeal_of_a_removed_task_is_refused_and_changes_nothing() -> None:
    heard = Heard()
    rig = await waiting_rig(heard=heard)
    await send(rig.session, RemoveTask(task_id="5"))
    lane = work_lane_of(rig.session)
    assert lane is not None
    [appeal] = lane.appeals.appeals

    rig.answer(answering("remove", REMOVE_NOTE))
    await eventually(lambda: len(heard.answers) == 1)

    assert heard.answers[0] == Reply(word_task_gone(appeal), is_error=True)
    assert proof_states(rig) == ["confirmed"]
    assert list_dismissed(rig) == []
    assert not any("removed on appeal" in notice for notice in rig.seen.notices())
    await rig.close()


async def test_a_second_appeal_of_the_same_test_by_the_task_is_refused() -> None:
    heard = Heard()
    rig = await waiting_rig(appeals(heard), heard=heard)

    rig.answer(answering("keep"))
    await eventually(lambda: len(heard.appeals) == 2)

    assert (heard.appeals[1].text, heard.appeals[1].is_error) == (
        word_appealed_again(TEST_FILE, "behaviour"),
        True,
    )
    await rig.close()


async def test_an_appeal_of_a_path_outside_the_spec_copy_is_refused() -> None:
    heard = Heard()
    rig = await appealed_rig(appeals(heard, test="src/parse.py"), heard=heard)

    assert (heard.appeals[0].text, heard.appeals[0].is_error) == (
        word_not_spec_test("src/parse.py"),
        True,
    )
    assert heard.planner == []
    await rig.close()


async def test_an_appeal_with_the_planner_disabled_is_refused() -> None:
    heard = Heard()
    roles: dict[str, Role] = {
        **ROLES,
        PLANNER: ROLES[PLANNER].model_copy(update={"enabled": False}),
    }
    rig = await appealed_rig(appeals(heard), heard=heard, roles=roles)

    assert (heard.appeals[0].text, heard.appeals[0].is_error) == (NO_PLANNER, True)
    await rig.close()


async def test_an_appeal_with_no_planner_role_is_refused() -> None:
    heard = Heard()
    roles = {name: role for name, role in ROLES.items() if name != PLANNER}
    rig = await appealed_rig(appeals(heard), heard=heard, roles=roles)

    assert (heard.appeals[0].text, heard.appeals[0].is_error) == (NO_PLANNER, True)
    await rig.close()


def coder_tools(launcher: ScriptedLauncher) -> list[tuple[str, ...]]:
    return [launch.tools for launch in launcher.launches if launch.agent.role == CODER]


async def plain_run(
    tree: FakeTree, heard: Heard, test: str = TEST_FILE, **options: Any
) -> ScriptedLauncher:
    session, _, launcher = session_for(appeals(heard, test=test), tree=tree, **options)
    await send(session, AddTask(task=TaskSpec(prompt="Fix the crash.")))
    await send(session, RunTasks())
    await eventually(lambda: len(heard.appeals) == 1)
    await session.close()
    return launcher


async def test_a_task_without_proofs_in_a_project_without_a_spec_folder_isnt_offered_appeals() -> (
    None
):
    heard = Heard()

    launcher = await plain_run(FakeTree(), heard)

    [tools] = coder_tools(launcher)
    assert APPEAL_SPEC not in tools
    assert (heard.appeals[0].text, heard.appeals[0].is_error) == (NOTHING_TO_APPEAL, True)


async def test_a_task_in_a_project_with_a_spec_folder_is_offered_appeals() -> None:
    heard = Heard()
    tree = FakeTree()
    tree.tracked = {tree.base: ["spec/orbit.toml", TEST_FILE]}
    tree.files = {(tree.base, TEST_FILE): TEST_TEXT, (tree.base, "spec/orbit.toml"): ""}

    launcher = await plain_run(tree, heard)

    [tools] = coder_tools(launcher)
    assert APPEAL_SPEC in tools
    assert not heard.appeals[0].is_error


@pytest.mark.parametrize(
    ("configured", "tracked", "test"),
    [
        (
            "checks",
            ["checks/orbit.toml", "checks/bug-regression/t.py"],
            "checks/bug-regression/t.py",
        ),
        (
            None,
            ["spec/foo_spec.rb", "orbit-spec/bug-regression/t.py"],
            "orbit-spec/bug-regression/t.py",
        ),
    ],
    ids=["the configured folder tracked", "only a default tracked"],
)
async def test_an_appeal_reads_its_test_from_the_spec_folder_its_work_starts_on(
    configured: str | None, tracked: list[str], test: str
) -> None:
    heard = Heard()
    tree = FakeTree()
    tree.tracked = {tree.base: tracked}
    tree.files = {(tree.base, path): path for path in tracked}

    await plain_run(tree, heard, test, spec_folder=configured)

    assert not heard.appeals[0].is_error
    assert tree.commits == []
    assert (await tree.head(), frozenset(list_spec_candidates(configured))) in tree.asked_under


async def test_a_coder_carrying_a_proof_is_offered_appeals() -> None:
    heard = Heard()
    rig = await waiting_rig(heard=heard)

    [tools] = coder_tools(rig.launcher)
    assert APPEAL_SPEC in tools
    await rig.close()


async def reopen(rig: Rig, *coders: Script) -> tuple[WorkspaceHost, ScriptedLauncher]:
    await rig.close()
    session, _, launcher = session_for(
        *coders,
        tree=rig.tree,
        review=True,
        habitat_runtime=FakeBuildRuntime(),
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR),
        verification=checking((LINT,), PlacedSteps()),
        store=rig.store,
    )
    await opened(session, ActivateSession(session=SESSION))
    return session, launcher


async def test_an_open_appeal_survives_a_restart_and_is_answered_after_it() -> None:
    heard = Heard()
    rig = await waiting_rig(heard=heard)
    session, launcher = await reopen(rig, completes(heard))
    task = board_of(session).get("5")
    assert (task.status, task.reason) == ("pending", word_appeal_waiting("A1"))
    await send(session, RunTasks())
    assert len(heard.tasks) == 1

    gate, given = asyncio.Event(), [answering("keep")]
    gate.set()
    launcher.planner_turns = [answers(heard, launcher, gate, given)]
    await plan(session, "Answer the appeal.")
    await eventually(lambda: board_of(session).get("5").status == "completed")

    assert not heard.answers[0].is_error
    assert "Task 5 appeals" not in heard.planner[1]
    assert "was answered keep by the planner" in heard.tasks[1]
    await session.close()


async def test_removing_the_task_waiting_on_its_appeal_starts_the_run_again() -> None:
    heard = Heard()
    rig = await waiting_rig(completes(heard), heard=heard)
    await send(rig.session, AddTask(task=TaskSpec(prompt="Add a flag.")))

    await send(rig.session, RemoveTask(task_id="5"))

    await eventually(lambda: board_of(rig.session).get("6").status == "completed")
    assert APPEAL_DROPPED_NOTE in rig.seen.notices()
    assert heard.tasks[1].startswith("Add a flag.")
    await rig.close()


def store_fixing_a_scenario() -> FakeStore:
    """A store whose session's task 5 is the fix of its failing scenario S1."""
    failing = replace(
        LATE_LOGIN, session_id=SESSION, approval="approved", status="failing", writing="written"
    )
    prompt = word_scenario_fix(StoredScenario(1, failing), "It never logs in.", ())
    fix = TASKS[-1].model_copy(
        update={"task": TaskSpec(prompt=prompt), "origin": SCENARIO_FIX_ORIGIN}
    )
    store = store_with(saved(SESSION, *TASKS[:-1], fix, reviews=LANE))
    store.scenarios[1] = failing
    store.last_scenario_id = 1
    return store


async def test_retiring_the_scenario_whose_fix_waits_on_its_appeal_starts_the_run_again() -> None:
    heard = Heard()
    rig = await waiting_rig(completes(heard), heard=heard, store=store_fixing_a_scenario())
    await send(rig.session, AddTask(task=TaskSpec(prompt="Add a flag.")))

    assert "batch-2" in lane_of(rig.session).planner.open_batches

    await send(rig.session, RetireScenarios(scenario_ids=(1,)))

    await eventually(lambda: board_of(rig.session).get("6").status == "completed")
    assert rig.task().status == "cancelled"
    assert "batch-2" not in lane_of(rig.session).planner.open_batches
    assert APPEAL_DROPPED_NOTE in rig.seen.notices()
    assert heard.tasks[1].startswith("Add a flag.")
    await rig.close()


async def test_a_dismissal_on_appeal_of_a_finding_the_review_no_longer_holds_changes_nothing() -> (
    None
):
    heard = Heard()
    rig = await waiting_rig(heard=heard)
    lane = lane_of(rig.session)
    before = lane.snapshot()

    await lane.dismiss_on_appeal("batch-9", "F1", "Gone.")
    await lane.dismiss_on_appeal("batch-1", "F9", "Gone.")

    assert lane.snapshot() == before
    await rig.close()
