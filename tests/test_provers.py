import asyncio
from collections.abc import Awaitable, Callable, Collection, Sequence
from contextlib import suppress
from dataclasses import replace
from typing import Any

import pytest

from orbit.agent.application.finding_details import show_stored_finding
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, Reply, TreeFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.proving import CannotProve, ProofByTest
from orbit.agent.domain.reviews import (
    BatchReview,
    BatchSnapshot,
    CommitReview,
    Finding,
    LaneSnapshot,
    PlannerSnapshot,
    ReviewGroup,
    ReviewJob,
    ReviewLimits,
    Severity,
)
from orbit.agent.domain.spec_folder import TrackedFile
from orbit.agent.domain.tools import (
    ATTACH_PROOF,
    CANNOT_PROVE,
)
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.execution import ignore_change
from orbit.protocol import (
    CODER,
    FINAL_STATUSES,
    OTHER_KIND,
    PROVER,
    REVIEWER,
    STALE_DOCS_KIND,
    TEST_PROOF,
    ActivateSession,
    Event,
    FindingProofState,
    FindingShown,
    ProvedFinding,
    RemoveTask,
    RunTasks,
    ShowFinding,
    Snapshot,
    TaskSpec,
    TaskState,
    TaskStatus,
    TurnEndReason,
    Usage,
)
from orbit.tracing import SpanName
from tests.agent_fakes import (
    LINT,
    ROLES,
    START,
    TRIGGERS,
    WORKSPACE,
    Call,
    FakeStore,
    FakeTree,
    ScriptedLauncher,
    Ticks,
    board,
    board_of,
    boards,
    build_host,
    build_lens,
    checking,
    claims_done,
    halt_of,
    lane_of,
    last_of,
    read_reviews,
    send,
    session_for,
    settle,
    start,
)
from tests.habitat_fakes import CHECKOUTS, FakeCheckouts, FakeSpecCopies
from tests.habitat_path import LOCAL_HABITATS, LOCAL_MIRROR
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import LandingTree, SetSteps
from tests.session_builders import opened, saved, store_with
from tests.sleep_clocks import Waits
from tests.telemetry_helpers import Traced, read_attributes
from tests.waiting import eventually

BUGS = "bugs-reviewer"
FIT = "fit-reviewer"
LIMIT = "You've hit your session limit · resets 6pm (UTC)"

PROVING_ROLES = {
    **ROLES,
    BUGS: build_lens(blocking=True).model_copy(update={"provable": True}),
    FIT: build_lens(blocking=False),
}


def lens_trigger(role: str) -> Trigger:
    return Trigger(
        on="task_landed",
        role=role,
        prompt=f"Look at {{commit}} as {role}.",
        guards=("review-rounds",),
    )


MERGE = Trigger(
    on="reviews_finished", role=REVIEWER, prompt="{title}\n\n{findings}", when={"findings": "some"}
)

OFF = {
    name: TRIGGERS[name].model_copy(update={"enabled": False}) for name in ("review", "merge-pass")
}

OFF_PROVE = TRIGGERS["prove"].model_copy(update={"enabled": False})

PROVING_TRIGGERS = {
    **TRIGGERS,
    **OFF,
    "bugs": lens_trigger(BUGS),
    "fit": lens_trigger(FIT),
    "merge": MERGE,
}

Play = Callable[[Call], Awaitable[TurnEndReason]]


class Cast:
    """Agents acting on their tasks by prompt: each fetches its task and plays the next play of the
    first cue among ``plays`` its brief holds with plays left."""

    def __init__(self, plays: dict[str, list[Play]]) -> None:
        self.plays = {cue: list(each) for cue, each in plays.items()}

    async def __call__(self, call: Call) -> TurnEndReason:
        brief = (await call("get_task")).text
        cue = next(cue for cue, plays in self.plays.items() if cue in brief and plays)
        return await self.plays[cue].pop(0)(call)


async def codes(call: Call) -> TurnEndReason:
    await call("complete_task", summary="Done")
    return "completed"


Found = tuple[str, Severity, str]


def reports(*findings: Found) -> Play:
    async def look(call: Call) -> TurnEndReason:
        for title, severity, kind in findings:
            await call("report_finding", title=title, body="Why.", severity=severity, kind=kind)
        await call("complete_task", summary="Looked")
        return "completed"

    return look


def cannot_prove(finding: str, replies: list[Reply] | None = None) -> Play:
    async def prove(call: Call) -> TurnEndReason:
        reply = await call(CANNOT_PROVE, finding=finding, reason="The case can't happen.")
        if replies is not None:
            replies.append(reply)
        return "completed"

    return prove


async def gives_up(call: Call) -> TurnEndReason:
    await call("give_up", reason="No way in.")
    return "completed"


async def exits(call: Call) -> TurnEndReason:
    return "completed"


async def hangs(call: Call) -> TurnEndReason:
    await asyncio.Event().wait()
    raise AssertionError("unreachable")


def prove_cue(finding: str) -> str:
    return f"Prove finding {finding} of the review"


def proving_session(
    cast: Cast, *merges: Play, **options: Any
) -> tuple[WorkspaceHost, ScriptedLauncher]:
    defaults: dict[str, Any] = {
        "roles": PROVING_ROLES,
        "triggers": PROVING_TRIGGERS,
        "tree": LandingTree(),
        "verification": checking((LINT,), SetSteps()),
        "review_limits": ReviewLimits(slots=1),
    }
    session, _, launcher = session_for(
        *[cast] * 20, reviewers=merges, review=True, **(defaults | options)
    )
    return session, launcher


async def run_through(session: WorkspaceHost) -> list[Event]:
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()
    return events


def shown(tasks: tuple[TaskState, ...]) -> list[tuple[str, str, TaskStatus]]:
    return [(t.task.role, t.origin, t.status) for t in tasks]


def proofs(state: TaskState) -> list[tuple[str, str | None]]:
    return [(finding.id, finding.proof) for finding in state.findings]


def is_after_provers(events: list[Event]) -> bool:
    merging = (tasks for tasks in boards(events) if _has_role(tasks, REVIEWER))
    return all(_have_provers_ended(tasks) for tasks in merging)


def _has_role(tasks: tuple[TaskState, ...], role: str) -> bool:
    return any(t.task.role == role for t in tasks)


def _have_provers_ended(tasks: tuple[TaskState, ...]) -> bool:
    return all(t.status in FINAL_STATUSES for t in tasks if t.task.role == PROVER)


STALE: Found = ("Docs say 3", "blocking", STALE_DOCS_KIND)
STALE_NORMAL: Found = ("Docs say 4", "normal", STALE_DOCS_KIND)
MISFIT: Found = ("Doesn't fit", "normal", OTHER_KIND)


async def test_a_commit_review_proves_only_its_provable_findings_before_the_merge_pass() -> None:
    cast = Cast(
        {
            "Make it faster": [codes],
            f"as {BUGS}": [reports(STALE, STALE_NORMAL)],
            f"as {FIT}": [reports(MISFIT)],
            prove_cue("F1"): [gives_up],
        }
    )
    session, _ = proving_session(cast, claims_done)
    events = await run_through(session)

    tasks = board(events)
    assert shown(tasks) == [
        (CODER, "manual", "completed"),
        (BUGS, "bugs", "completed"),
        (FIT, "fit", "completed"),
        (PROVER, "prove", "gave_up"),
        (REVIEWER, "merge", "completed"),
    ]
    assert tasks[3].queued_as == "review"
    assert tasks[3].reviewed == ("1",)
    assert tasks[3].proves == ProvedFinding(task="2", finding="F1")
    assert [t.proves for t in tasks if t.task.role != PROVER] == [None] * 4
    assert tasks[3].task.prompt.startswith("Prove finding F1 of the review of commit")
    assert proofs(tasks[1]) == [("F1", "unproven"), ("F2", "not_applicable")]
    assert proofs(tasks[2]) == [("F3", "not_applicable")]
    assert is_after_provers(events)


def merges_seeing(store: FakeStore, seen: list[tuple[Finding, ...]]) -> Play:
    """A merge pass noting its review's findings, as saved when it starts, then claiming done."""

    async def merge(call: Call) -> TurnEndReason:
        await call("get_task")
        groups = read_reviews(store).groups.values()
        seen.extend(group.findings for group in groups if group.merges)
        await call("complete_task", summary="Merged")
        return "completed"

    return merge


def notes(findings: tuple[Finding, ...]) -> list[tuple[str, str | None, str | None, str | None]]:
    return [(f.id, f.proof, f.proof_note, f.prover) for f in findings]


async def test_provers_past_proofs_per_review_leave_their_findings_unproven_with_the_cap_note() -> (
    None
):
    found: tuple[Found, ...] = (
        ("Bug 1", "normal", OTHER_KIND),
        ("Bug 2", "normal", OTHER_KIND),
        ("Bug 3", "blocking", OTHER_KIND),
    )
    cast = Cast(
        {
            "Make it faster": [codes],
            f"as {BUGS}": [reports(*found)],
            f"as {FIT}": [reports()],
            prove_cue("F3"): [cannot_prove("F3")],
            prove_cue("F1"): [cannot_prove("F1")],
        }
    )
    store, seen = FakeStore(), list[tuple[Finding, ...]]()
    session, _ = proving_session(
        cast, merges_seeing(store, seen), store=store, review_limits=ReviewLimits(slots=1, proofs=2)
    )
    events = await run_through(session)

    provers = [t.task.prompt.split("\n")[0] for t in board(events) if t.task.role == PROVER]
    assert provers == [
        "Prove finding F3 of the review of commit c1",
        "Prove finding F1 of the review of commit c1",
    ]
    assert [t.proves for t in board(events) if t.task.role == PROVER] == [
        ProvedFinding(task="2", finding="F3"),
        ProvedFinding(task="2", finding="F1"),
    ]
    assert notes(seen[0]) == [
        ("F1", "unproven", "The case can't happen.", "5"),
        ("F2", "unproven", "Past proofs_per_review (2): not proved.", None),
        ("F3", "unproven", "The case can't happen.", "4"),
    ]


TIMED_ROLES = {
    **PROVING_ROLES,
    PROVER: PROVING_ROLES[PROVER].model_copy(update={"timeout_minutes": 0.002}),
}


def finding_one(prover: Play) -> Cast:
    return Cast(
        {
            "Make it faster": [codes],
            f"as {BUGS}": [reports(("Crash on empty input", "normal", OTHER_KIND))],
            f"as {FIT}": [reports()],
            prove_cue("F1"): [prover],
        }
    )


@pytest.mark.parametrize(
    ("prover", "roles", "status", "note"),
    [
        (cannot_prove("F1"), PROVING_ROLES, "completed", "The case can't happen."),
        (gives_up, PROVING_ROLES, "gave_up", "The prover gave up: No way in."),
        (exits, PROVING_ROLES, "error", "The prover's task ended in error: "),
        (hangs, TIMED_ROLES, "error", "The prover's task ended in error: agent-4 ran out of time"),
    ],
    ids=["cannot prove", "gives up", "ends in error", "times out"],
)
async def test_a_prover_ending_leaves_its_finding_unproven_saying_how_then_the_merge_pass_runs(
    prover: Play, roles: dict[str, Any], status: TaskStatus, note: str
) -> None:
    store, seen = FakeStore(), list[tuple[Finding, ...]]()
    session, _ = proving_session(
        finding_one(prover), merges_seeing(store, seen), store=store, roles=roles
    )
    events = await run_through(session)

    assert shown(board(events))[3:] == [
        (PROVER, "prove", status),
        (REVIEWER, "merge", "completed"),
    ]
    [(finding_id, proof, proof_note, prover_id)] = notes(seen[0])
    assert (finding_id, proof, prover_id) == ("F1", "unproven", "4")
    assert proof_note is not None
    assert proof_note.startswith(note)
    assert is_after_provers(events)


def limited_once(launchers: list[ScriptedLauncher]) -> Play:
    async def prove(call: Call) -> TurnEndReason:
        launchers[0].turn_errors.append(LIMIT)
        return "completed"

    return prove


async def stopped_by_a_limit(
    *provers: Play, store: FakeStore, seen: list[tuple[Finding, ...]], waits: Waits
) -> WorkspaceHost:
    launchers: list[ScriptedLauncher] = []
    cast = finding_one(limited_once(launchers))
    cast.plays[prove_cue("F1")].extend(provers)
    session, launcher = proving_session(
        cast, merges_seeing(store, seen), store=store, pause=waits.pause
    )
    launchers.append(launcher)
    await start(session)
    await eventually(
        lambda: (
            len(launcher.launches) == 4
            and [t.status for t in board_of(session).tasks][3:] == ["pending"]
        )
    )
    await quiet_within(0.05)
    return session


async def test_a_prover_stopped_by_a_usage_limit_leaves_its_finding_pending_until_it_ends() -> None:
    store, seen, waits = FakeStore(), list[tuple[Finding, ...]](), Waits()
    session = await stopped_by_a_limit(gives_up, store=store, seen=seen, waits=waits)

    tasks = board_of(session).tasks
    assert [t.task.role for t in tasks] == [CODER, BUGS, FIT, PROVER]
    assert proofs(tasks[1]) == [("F1", "pending")]
    events: list[Event] = []
    collecting = asyncio.ensure_future(settle(session, events))
    waits.release.set()
    await asyncio.wait_for(collecting, 10)
    await session.close()

    assert shown(board(events))[3:] == [
        (PROVER, "prove", "gave_up"),
        (REVIEWER, "merge", "completed"),
    ]
    assert notes(seen[0]) == [("F1", "unproven", "The prover gave up: No way in.", "4")]


async def test_a_prover_taken_off_the_board_leaves_its_finding_unproven_and_merging_queued() -> (
    None
):
    store, seen, waits = FakeStore(), list[tuple[Finding, ...]](), Waits()
    session = await stopped_by_a_limit(store=store, seen=seen, waits=waits)
    await send(session, RemoveTask(task_id="4"))
    await eventually(lambda: [t.task.role for t in board_of(session).tasks][3:] == [REVIEWER])
    await session.close()

    group = read_reviews(store).groups["batch-1"]
    assert notes(group.findings) == [("F1", "unproven", "The prover's task was removed.", "4")]
    assert (group.stage, group.ended) == ("merging", ("2", "3", "4"))


TWO_FOUND: tuple[Found, ...] = (("Bug 1", "normal", OTHER_KIND), ("Bug 2", "normal", OTHER_KIND))


def trying_the_lane(session: list[WorkspaceHost], replies: list[Reply]) -> Play:
    """A prover of F2 that, once F1 is unproven, asks the review lane to record F1 unproven again
    as F1's prover, the lens and the coder's task, then says it can't prove F1, then F2."""

    async def prove(call: Call) -> TurnEndReason:
        lane = lane_of(session[0])
        again = CannotProve("F1", "Again.")
        replies.extend([await lane.cannot_prove(task_id, again) for task_id in ("4", "2", "1")])
        replies.append(await call(CANNOT_PROVE, finding="F1", reason="Not mine."))
        replies.append(await call(CANNOT_PROVE, finding="F2", reason="The case can't happen."))
        return "completed"

    return prove


async def test_only_the_prover_booked_for_a_pending_finding_can_say_it_cant_prove_it() -> None:
    replies: list[Reply] = []
    hosts: list[WorkspaceHost] = []
    cast = Cast(
        {
            "Make it faster": [codes],
            f"as {BUGS}": [reports(*TWO_FOUND)],
            f"as {FIT}": [reports()],
            prove_cue("F1"): [cannot_prove("F1", replies)],
            prove_cue("F2"): [trying_the_lane(hosts, replies)],
        }
    )
    store, seen = FakeStore(), list[tuple[Finding, ...]]()
    session, _ = proving_session(cast, merges_seeing(store, seen), store=store)
    hosts.append(session)
    await run_through(session)

    refused = Reply("Only a prover booked for that finding can say it can't prove it.", True)
    assert replies == [
        Reply("Recorded: F1 is unproven. End your turn now."),
        refused,
        refused,
        refused,
        refused,
        Reply("Recorded: F2 is unproven. End your turn now."),
    ]
    assert notes(seen[0]) == [
        ("F1", "unproven", "The case can't happen.", "4"),
        ("F2", "unproven", "The case can't happen.", "5"),
    ]


async def test_cannot_prove_from_a_task_of_no_review_is_refused() -> None:
    session, _ = proving_session(Cast({}))
    reply = await lane_of(session).cannot_prove("9", CannotProve("F1", "No."))
    await session.close()

    assert reply == Reply("Only a prover booked for that finding can say it can't prove it.", True)


def no_prover(roles: dict[str, Any] = PROVING_ROLES, **options: Any) -> dict[str, Any]:
    return {"roles": roles, **options}


@pytest.mark.parametrize(
    "options",
    [
        no_prover(verification=checking((), SetSteps())),
        no_prover(triggers={**PROVING_TRIGGERS, "prove": OFF_PROVE}),
        no_prover(
            {**PROVING_ROLES, PROVER: PROVING_ROLES[PROVER].model_copy(update={"enabled": False})}
        ),
        no_prover(review_limits=ReviewLimits(slots=1, proofs=0)),
    ],
    ids=["no task checks", "prove disabled", "prover disabled", "a cap of 0"],
)
async def test_a_review_that_queues_no_prover_keeps_no_proof_states_and_merges_at_once(
    options: dict[str, Any],
) -> None:
    store, seen = FakeStore(), list[tuple[Finding, ...]]()
    cast = finding_one(exits)
    session, _ = proving_session(cast, merges_seeing(store, seen), store=store, **options)
    events = await run_through(session)

    assert [t.task.role for t in board(events)] == [CODER, BUGS, FIT, REVIEWER]
    assert notes(seen[0]) == [("F1", None, None, None)]


JOB = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))
FOUND = Finding(
    id="F1",
    role=BUGS,
    title="Crash on empty input",
    body="Why.",
    severity="normal",
    kind=OTHER_KIND,
    reported_in="2",
)
PENDING = replace(FOUND, proof="pending", prover="3")


def saved_proving(prover: TaskStatus) -> tuple[tuple[TaskState, ...], LaneSnapshot]:
    done = TaskState(id="1", task=TaskSpec(prompt="Make it faster."), status="completed")
    lens = TaskState(
        id="2",
        task=TaskSpec(prompt=f"Look at c1 as {BUGS}.", role=BUGS),
        status="completed",
        origin="bugs",
        queued_as="review",
    )
    proving = TaskState(
        id="3",
        task=TaskSpec(prompt="Prove finding F1 of the review of commit c1", role=PROVER),
        status=prover,
        origin="prove",
        queued_as="review",
    )
    group = ReviewGroup(
        JOB, lenses=("2",), ended=("2",), findings=(PENDING,), stage="proving", provers=("3",)
    )
    lane = LaneSnapshot(
        planner=PlannerSnapshot(next_batch=2, batches={"batch-1": BatchSnapshot(round=1, cap=5)}),
        jobs={"2": JOB, "3": JOB},
        batches={"2": "batch-1", "3": "batch-1"},
        groups={"batch-1": group},
    )
    return (done, lens, proving), lane


async def reopened(prover: TaskStatus) -> tuple[Snapshot, FakeStore, ScriptedLauncher]:
    tasks, lane = saved_proving(prover)
    store = store_with(saved("auth", *tasks, reviews=lane))
    parts = {"store": store, "clock": Ticks(), "new_id": lambda: "session-1"}
    session, launcher = build_host(
        tree=FakeTree(),
        review=True,
        roles=PROVING_ROLES,
        triggers=PROVING_TRIGGERS,
        parts=parts,
    )
    events = await opened(session, ActivateSession(session="auth"))
    await quiet_within(0.05)
    await session.close()
    return last_of(Snapshot, events), store, launcher


async def test_a_review_restored_proving_whose_prover_was_interrupted_queues_the_merge_pass() -> (
    None
):
    snapshot, store, launcher = await reopened("running")

    assert shown(snapshot.tasks)[2:] == [
        (PROVER, "prove", "cancelled"),
        (REVIEWER, "merge", "pending"),
    ]
    group = read_reviews(store).groups["batch-1"]
    assert notes(group.findings) == [
        (
            "F1",
            "unproven",
            "The prover's task was stopped: Interrupted: orbit stopped while it ran.",
            "3",
        )
    ]
    assert (group.stage, group.merges) == ("merging", ("4",))
    assert proofs(snapshot.tasks[1]) == [("F1", "unproven")]
    assert launcher.launches == []


async def test_a_review_restored_proving_with_its_prover_still_to_run_waits_for_it() -> None:
    snapshot, store, _ = await reopened("pending")

    assert [t.task.role for t in snapshot.tasks] == [CODER, BUGS, PROVER]
    group = read_reviews(store).groups["batch-1"]
    assert (group.stage, group.findings) == ("proving", (PENDING,))


def tracking_foreign_spec(tree: LandingTree) -> None:
    tree.tracked = {commit: ["spec/test_old.py", "src/app.py"] for commit in ("base", "c1")}


def failing_to_list(tree: LandingTree) -> None:
    tree.failures["list_tracked_under"] = TreeFailed("git ls-tree failed")


def listing_only_the_candidates(tree: LandingTree) -> None:
    tracking_foreign_spec(tree)
    tree.failures["tracked_files"] = TreeFailed("git ls-tree failed")


@pytest.mark.parametrize(
    ("change", "folder"),
    [
        (ignore_change, "spec"),
        (tracking_foreign_spec, "orbit-spec"),
        (failing_to_list, "spec"),
        (listing_only_the_candidates, "orbit-spec"),
    ],
    ids=[
        "no spec folder",
        "a spec folder not orbit's",
        "git can't list the files",
        "git lists only the candidates",
    ],
)
async def test_a_provers_prompt_names_the_spec_folder_at_the_reviewed_commit(
    change: Callable[[LandingTree], None], folder: str
) -> None:
    tree = LandingTree()

    async def looks_last(call: Call) -> TurnEndReason:
        change(tree)
        return await reports()(call)

    cast = finding_one(exits)
    cast.plays[f"as {FIT}"] = [looks_last]
    session, _ = proving_session(cast, claims_done, tree=tree)
    events = await run_through(session)

    prompt = board(events)[3].task.prompt
    assert f" {folder}/bug-regression/" in prompt
    assert f" {folder}/lint/" in prompt


@pytest.mark.parametrize(
    "tracked",
    [["checks/orbit.toml", "src/app.py"], ["spec/test_old.py", "src/app.py"]],
    ids=["the configured folder tracked", "only a default tracked"],
)
async def test_a_provers_prompt_names_the_configured_spec_folder(tracked: list[str]) -> None:
    tree = LandingTree()

    async def looks_last(call: Call) -> TurnEndReason:
        tree.tracked = {commit: tracked for commit in ("base", "c1")}
        return await reports()(call)

    cast = finding_one(exits)
    cast.plays[f"as {FIT}"] = [looks_last]
    session, _ = proving_session(cast, claims_done, tree=tree, spec_folder="checks")
    events = await run_through(session)

    prompt = board(events)[3].task.prompt
    assert " checks/bug-regression/" in prompt
    assert " spec/bug-regression/" not in prompt


async def test_a_review_restored_with_its_lenses_over_queues_its_provers_quietly() -> None:
    tasks, lane = saved_proving("pending")
    reviewing = replace(lane.groups["batch-1"], stage="reviewing", provers=(), findings=(FOUND,))
    restored = {"groups": {"batch-1": reviewing}, "jobs": {"2": JOB}, "batches": {"2": "batch-1"}}
    store = store_with(saved("auth", *tasks[:2], reviews=lane.model_copy(update=restored)))
    parts = {"store": store, "clock": Ticks(), "new_id": lambda: "session-1"}
    session, launcher = build_host(
        tree=FakeTree(),
        review=True,
        roles=PROVING_ROLES,
        triggers=PROVING_TRIGGERS,
        task_checks=(LINT,),
        parts=parts,
    )
    events = await opened(session, ActivateSession(session="auth"))
    await quiet_within(0.05)
    await session.close()

    snapshot = last_of(Snapshot, events)
    assert shown(snapshot.tasks)[2:] == [(PROVER, "prove", "pending")]
    group = read_reviews(store).groups["batch-1"]
    assert (group.stage, group.provers) == ("proving", ("3",))
    assert notes(group.findings) == [("F1", "pending", None, "3")]
    assert launcher.launches == []


async def test_a_review_restored_merging_after_its_provers_queues_the_merge_pass_not_provers() -> (
    None
):
    tasks, lane = saved_proving("completed")
    unproven = replace(PENDING, proof="unproven", proof_note="The case can't happen.")
    merging = replace(lane.groups["batch-1"], stage="merging", findings=(unproven,), merges=())
    store = store_with(
        saved("auth", *tasks, reviews=lane.model_copy(update={"groups": {"batch-1": merging}}))
    )
    parts = {"store": store, "clock": Ticks(), "new_id": lambda: "session-1"}
    session, launcher = build_host(
        tree=FakeTree(),
        review=True,
        roles=PROVING_ROLES,
        triggers=PROVING_TRIGGERS,
        task_checks=(LINT,),
        parts=parts,
    )
    events = await opened(session, ActivateSession(session="auth"))
    await quiet_within(0.05)
    await session.close()

    snapshot = last_of(Snapshot, events)
    assert shown(snapshot.tasks)[2:] == [
        (PROVER, "prove", "completed"),
        (REVIEWER, "merge", "pending"),
    ]
    group = read_reviews(store).groups["batch-1"]
    assert notes(group.findings) == [("F1", "unproven", "The case can't happen.", "3")]
    assert (group.stage, group.merges) == ("merging", ("4",))
    assert launcher.launches == []


TEST_FILE = "spec/bug-regression/test_parse.py"
TEST_TEXT = "def test_parse():\n    assert parse('') == 3\n"
PYTEST = ("uv", "run", "pytest", TEST_FILE)
FOLDER_PYTEST = ("uv", "run", "pytest", "spec/bug-regression")
ASSERTED = StepFailed("E   assert 2 == 3\n1 failed", 1)


class ProofSteps(SetSteps):
    """Steps as :class:`SetSteps` runs them, but for a proof's runs, which come out as
    :attr:`proof_outcomes` says, in turn, failing on an assertion once they run out, each noted
    with the root it ran in; while :attr:`gate` is set, each proof run waits for it first."""

    def __init__(self, *outcomes: StepOutcome) -> None:
        super().__init__()
        self.proof_outcomes = list(outcomes)
        self.proof_runs: list[tuple[tuple[str, ...], str]] = []
        self.gate: asyncio.Event | None = None

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if not step.name.startswith(("Proof run", "Hidden variant run")):
            return await super().__call__(step, root, place)
        self.proof_runs.append((step.command, root))
        if self.gate is not None:
            await self.gate.wait()
        return self.proof_outcomes.pop(0) if self.proof_outcomes else ASSERTED


class ProverCopy:
    """The fake checkouts of a session whose prover's copy holds :attr:`changes` once the prover
    plays."""

    def __init__(self) -> None:
        self.checkouts = FakeCheckouts()
        self.spec_copies = FakeSpecCopies()
        self.changes: dict[str, str | None] = {TEST_FILE: TEST_TEXT, "src/app.py": "changed\n"}
        self.root = ""

    def fill(self) -> str:
        self.root = next(path for path, _ in reversed(self.checkouts.made) if "proof" not in path)
        self.checkouts.copy_changes[self.root] = dict(self.changes)
        return self.root


class TrackingTree(LandingTree):
    """A landing tree tracking ``listed`` and a Dockerfile at every commit, each holding its own
    path."""

    def __init__(self, listed: Sequence[str]) -> None:
        super().__init__()
        self.listed = [*listed, "Dockerfile"]

    async def tracked_files(self, commit: str) -> list[str]:
        return self.listed

    async def list_tracked_under(self, commit: str, folders: Collection[str]) -> list[str]:
        return [path for path in self.listed if path.split("/")[0] in folders and "/" in path]

    async def read_tracked_under(self, commit: str, folder: str) -> list[TrackedFile]:
        listed = await self.list_tracked_under(commit, (folder,))
        return [TrackedFile(path, "file", path.encode()) for path in listed]

    async def read_files(self, commit: str, paths: Sequence[str]) -> dict[str, str]:
        return {path: path for path in paths}


def attach_test(files: Sequence[str] = (TEST_FILE,), finding: str = "F1") -> dict[str, Any]:
    return {
        "finding": finding,
        "kind": "test",
        "files": list(files),
        "command": list(PYTEST),
        "folder_command": list(FOLDER_PYTEST),
    }


def attaches(copy: ProverCopy, replies: list[Reply], *calls: dict[str, Any]) -> Play:
    async def prove(call: Call) -> TurnEndReason:
        copy.fill()
        for arguments in calls:
            replies.append(await call(ATTACH_PROOF, **arguments))
        return "completed"

    return prove


def proof_session(
    prover: Play, steps: ProofSteps, copy: ProverCopy, store: FakeStore, **options: Any
) -> tuple[WorkspaceHost, list[tuple[Finding, ...]]]:
    seen: list[tuple[Finding, ...]] = []
    session, _ = proving_session(
        finding_one(prover),
        merges_seeing(store, seen),
        store=store,
        verification=checking((LINT,), steps),
        habitat_checkouts=HabitatCheckouts(copy.checkouts, LOCAL_MIRROR, copy.spec_copies),
        **options,
    )
    return session, seen


VARIANT_FILE = "spec/bug-regression/test_parse_boundary.py"
VARIANT_TEXT = "def test_parse_boundary():\n    assert parse('\\n') == 3\n"


def merges_briefed(store: FakeStore, seen: list[tuple[Finding, ...]], briefs: list[str]) -> Play:
    """A merge pass noting its brief and its review's findings, then claiming done."""

    async def merge(call: Call) -> TurnEndReason:
        briefs.append((await call("get_task")).text)
        groups = read_reviews(store).groups.values()
        seen.extend(group.findings for group in groups if group.merges)
        await call("complete_task", summary="Merged")
        return "completed"

    return merge


async def test_a_test_proof_with_a_hidden_variant_failing_three_times_stores_both() -> None:
    replies: list[Reply] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    copy.changes[VARIANT_FILE] = VARIANT_TEXT
    attached = {**attach_test(), "hidden": [VARIANT_FILE]}
    seen: list[tuple[Finding, ...]] = []
    briefs: list[str] = []
    session, _ = proving_session(
        finding_one(attaches(copy, replies, attached)),
        merges_briefed(store, seen, briefs),
        store=store,
        verification=checking((LINT,), steps),
        habitat_checkouts=HabitatCheckouts(copy.checkouts, LOCAL_MIRROR, copy.spec_copies),
    )
    await run_through(session)

    assert replies == [Reply("Orbit confirmed your proof: F1 is proven. End your turn now.")]
    [proof] = store.finding_proofs.values()
    assert proof.files == {TEST_FILE: TEST_TEXT}
    assert proof.hidden == {VARIANT_FILE: VARIANT_TEXT}
    assert len(steps.proof_runs) == 7
    [(_, state, note, _)] = notes(seen[0])
    assert state == "proven"
    for text in (note or "", *briefs):
        assert "test_parse_boundary" not in text
        assert VARIANT_TEXT not in text


async def test_a_confirmed_test_proof_is_stored_the_finding_proven_and_the_prover_done() -> None:
    replies: list[Reply] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    session, seen = proof_session(attaches(copy, replies, attach_test()), steps, copy, store)
    events = await run_through(session)

    assert replies == [Reply("Orbit confirmed your proof: F1 is proven. End your turn now.")]
    assert shown(board(events))[3:] == [
        (PROVER, "prove", "completed"),
        (REVIEWER, "merge", "completed"),
    ]
    [proof] = store.finding_proofs.values()
    assert (proof.session_id, proof.batch, proof.finding) == ("session-1", "batch-1", "F1")
    assert proof.kind == "test"
    assert proof.at > START
    assert proof.files == {TEST_FILE: TEST_TEXT}
    assert (proof.command, proof.output) == (PYTEST, ASSERTED.output)
    [(finding_id, state, note, _)] = notes(seen[0])
    assert (finding_id, state) == ("F1", "proven")
    assert note == (f"Proved by a test: uv run pytest {TEST_FILE}.\n\nE   assert 2 == 3\n1 failed")


async def test_a_proof_runs_in_a_fresh_checkout_holding_only_its_files_dropped_after() -> None:
    replies: list[Reply] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    session, _ = proof_session(attaches(copy, replies, attach_test()), steps, copy, store)
    await run_through(session)

    fresh = next(path for path, _ in copy.checkouts.made if path.endswith("/proof-4"))
    assert {root for _, root in steps.proof_runs} == {fresh}
    assert fresh != copy.root
    assert (fresh, {TEST_FILE: TEST_TEXT}) in copy.checkouts.written
    assert not any("src/app.py" in files for _, files in copy.checkouts.written)
    assert fresh in copy.checkouts.dropped


def attaches_then_checks(
    copy: ProverCopy, hosts: list[WorkspaceHost], heard: list[tuple[Reply, str | None]]
) -> Play:
    """A prover attaching its proof, noting each reply with its finding's proof state then, until
    orbit confirms it or it has tried three times."""

    async def prove(call: Call) -> TurnEndReason:
        copy.fill()
        for _ in range(3):
            reply = await call(ATTACH_PROOF, **attach_test())
            [finding] = board_of(hosts[0]).get("2").findings
            heard.append((reply, finding.proof))
            if not reply.is_error:
                break
        return "completed"

    return prove


async def test_a_refused_proof_leaves_the_finding_pending_and_the_prover_may_attach_again() -> None:
    hosts: list[WorkspaceHost] = []
    heard: list[tuple[Reply, str | None]] = []
    passed = StepPassed("1 passed")
    steps, copy, store = ProofSteps(passed, passed, passed), ProverCopy(), FakeStore()
    session, _ = proof_session(attaches_then_checks(copy, hosts, heard), steps, copy, store)
    hosts.append(session)
    await run_through(session)

    assert [reply.text.split(",")[0] for reply, _ in heard] == [
        "The test passed at c1",
        "Orbit confirmed your proof: F1 is proven. End your turn now.",
    ]
    assert [proof for _, proof in heard] == ["pending", "proven"]
    assert len(store.finding_proofs) == 1


def proves_with(copy: ProverCopy, replies: list[Reply], arguments: dict[str, Any]) -> Play:
    """A prover attaching one proof, then saying it can't prove its finding."""

    async def prove(call: Call) -> TurnEndReason:
        copy.fill()
        replies.append(await call(ATTACH_PROOF, **arguments))
        await call(CANNOT_PROVE, finding="F1", reason="Orbit refused it.")
        return "completed"

    return prove


@pytest.mark.parametrize(
    ("arguments", "outcomes", "refusal"),
    [
        (
            attach_test(),
            (StepPassed("1 passed"),) * 3,
            "The test passed at c1, so it doesn't show the bug.",
        ),
        (attach_test(), (StepKilled("Killed"),) * 4, "The test was killed."),
        (
            attach_test(("src/test_parse.py",)),
            (),
            "src/test_parse.py isn't in spec/bug-regression/, where a test's files go.",
        ),
    ],
    ids=["passes", "killed", "outside the folder"],
)
async def test_a_refused_proof_is_answered_with_why_and_stores_nothing(
    arguments: dict[str, Any],
    outcomes: tuple[StepOutcome, ...],
    refusal: str,
) -> None:
    replies: list[Reply] = []
    tree = TrackingTree(())
    steps, copy, store = ProofSteps(*outcomes), ProverCopy(), FakeStore()
    session, seen = proof_session(
        proves_with(copy, replies, arguments), steps, copy, store, tree=tree
    )
    await run_through(session)

    assert replies == [Reply(refusal, is_error=True)]
    assert store.finding_proofs == {}
    assert notes(seen[0]) == [("F1", "unproven", "Orbit refused it.", "4")]


def tries_the_lane(copy: ProverCopy, hosts: list[WorkspaceHost], replies: list[Reply]) -> Play:
    """F1's prover asking the review lane to confirm a proof of F1 as the lens and as a task of
    no review, then of F9, then saying it can't prove F1."""

    async def prove(call: Call) -> TurnEndReason:
        lane = lane_of(hosts[0])
        root = copy.fill()
        attachment = ProofByTest("F1", (TEST_FILE,), PYTEST, folder_command=FOLDER_PYTEST)
        for task_id in ("2", "9"):
            replies.append(await lane.attach_proof(task_id, attachment, root))
        replies.append(await call(ATTACH_PROOF, **attach_test(finding="F9")))
        await call(CANNOT_PROVE, finding="F1", reason="Not shown.")
        return "completed"

    return prove


async def test_only_the_prover_booked_for_a_pending_finding_can_attach_a_proof_of_it() -> None:
    hosts: list[WorkspaceHost] = []
    replies: list[Reply] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    session, _ = proof_session(tries_the_lane(copy, hosts, replies), steps, copy, store)
    hosts.append(session)
    await run_through(session)

    refused = Reply(
        "Only a prover booked for that finding can attach a proof of it, while it's pending.", True
    )
    assert replies == [refused] * 3
    assert steps.proof_runs == []
    assert store.finding_proofs == {}


def ends_unproven_while_confirming(
    copy: ProverCopy, hosts: list[WorkspaceHost], steps: ProofSteps, replies: list[Reply]
) -> Play:
    """F1's prover whose proof, while orbit runs it, the lane is told it can't prove."""

    async def prove(call: Call) -> TurnEndReason:
        lane = lane_of(hosts[0])
        attachment = ProofByTest("F1", (TEST_FILE,), PYTEST, folder_command=FOLDER_PYTEST)
        steps.gate = asyncio.Event()
        confirming = asyncio.ensure_future(lane.attach_proof("4", attachment, copy.fill()))
        await eventually(lambda: bool(steps.proof_runs))
        await lane.cannot_prove("4", CannotProve("F1", "Changed its mind."))
        steps.gate.set()
        replies.append(await confirming)
        await call(CANNOT_PROVE, finding="F1", reason="Done.")
        return "completed"

    return prove


async def test_a_proof_confirmed_after_its_finding_moved_on_is_refused_and_not_stored() -> None:
    hosts: list[WorkspaceHost] = []
    replies: list[Reply] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    prover = ends_unproven_while_confirming(copy, hosts, steps, replies)
    session, seen = proof_session(prover, steps, copy, store)
    hosts.append(session)
    await run_through(session)

    assert replies == [
        Reply(
            "Only a prover booked for that finding can attach a proof of it, while it's pending.",
            True,
        )
    ]
    assert store.finding_proofs == {}
    assert notes(seen[0]) == [("F1", "unproven", "Changed its mind.", "4")]


def cancels_a_confirmation(
    copy: ProverCopy, hosts: list[WorkspaceHost], steps: ProofSteps, heard: list[object]
) -> Play:
    """F1's prover whose proof's confirmation is cancelled while orbit runs it."""

    async def prove(call: Call) -> TurnEndReason:
        lane = lane_of(hosts[0])
        attachment = ProofByTest("F1", (TEST_FILE,), PYTEST, folder_command=FOLDER_PYTEST)
        steps.gate = asyncio.Event()
        confirming = asyncio.ensure_future(lane.attach_proof("4", attachment, copy.fill()))
        await eventually(lambda: bool(steps.proof_runs))
        confirming.cancel()
        with suppress(asyncio.CancelledError):
            await confirming
        [finding] = board_of(hosts[0]).get("2").findings
        heard.extend([finding.proof, list(copy.checkouts.dropped)])
        await call(CANNOT_PROVE, finding="F1", reason="Cancelled.")
        return "completed"

    return prove


async def test_a_cancelled_confirmation_drops_its_checkout_and_leaves_the_finding_pending() -> None:
    hosts: list[WorkspaceHost] = []
    heard: list[object] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    session, _ = proof_session(
        cancels_a_confirmation(copy, hosts, steps, heard), steps, copy, store
    )
    hosts.append(session)
    await run_through(session)

    [proof, dropped] = heard
    assert proof == "pending"
    assert isinstance(dropped, list)
    assert any(path.endswith("/proof-4") for path in dropped)
    assert store.finding_proofs == {}


async def test_git_failing_to_read_the_copy_refuses_the_proof_with_its_message() -> None:
    replies: list[Reply] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    prove = proves_with(copy, replies, attach_test())

    async def proves_unreadable(call: Call) -> TurnEndReason:
        copy.checkouts.read_failure = "fatal: bad object HEAD"
        return await prove(call)

    session, _ = proof_session(proves_unreadable, steps, copy, store)
    await run_through(session)

    assert replies == [Reply("Git failed reading your proof: fatal: bad object HEAD", True)]


def attaches_and_notes(
    copy: ProverCopy, hosts: list[WorkspaceHost], heard: list[tuple[Reply, str | None]]
) -> Play:
    async def prove(call: Call) -> TurnEndReason:
        copy.fill()
        reply = await call(ATTACH_PROOF, **attach_test())
        [finding] = board_of(hosts[0]).get("2").findings
        heard.append((reply, finding.proof))
        return "completed"

    return prove


async def test_a_proof_the_store_fails_to_save_halts_the_session_and_its_finding_stays() -> None:
    hosts: list[WorkspaceHost] = []
    heard: list[tuple[Reply, str | None]] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    store.finding_proof_failure = "disk full"
    session, _ = proof_session(attaches_and_notes(copy, hosts, heard), steps, copy, store)
    hosts.append(session)
    await start(session)
    await eventually(lambda: bool(heard))
    halted = halt_of(session).halted
    await session.close()

    assert heard == [
        (
            Reply("Orbit confirmed your proof but couldn't store it; the session halted.", True),
            "pending",
        )
    ]
    assert halted
    assert store.finding_proofs == {}


async def test_a_workspace_with_no_checkouts_isnt_taking_proofs() -> None:
    session, _ = proving_session(Cast({}), habitats=LOCAL_HABITATS)
    attachment = ProofByTest("F1", (TEST_FILE,), PYTEST, folder_command=FOLDER_PYTEST)
    reply = await lane_of(session).attach_proof("9", attachment, "/copy")
    await session.close()

    assert reply == Reply("Orbit isn't taking proofs.", True)


BATCH_JOB = ReviewJob(commits=("c1", "c2"), round=1, kind=BatchReview("batch-1", ("1",)))


async def test_a_batch_reviews_proof_runs_and_is_judged_at_its_last_commit() -> None:
    replies: list[Reply] = []
    passed = StepPassed("1 passed")
    steps, copy = ProofSteps(passed, passed, passed), ProverCopy()
    tasks, lane = saved_proving("pending")
    group = replace(lane.groups["batch-1"], job=BATCH_JOB)
    batched = {"groups": {"batch-1": group}, "jobs": {"2": BATCH_JOB, "3": BATCH_JOB}}
    store = store_with(saved("auth", *tasks, reviews=lane.model_copy(update=batched)))
    parts = {"store": store, "clock": Ticks(), "new_id": lambda: "session-1"}
    session, _ = build_host(
        Cast({prove_cue("F1"): [proves_with(copy, replies, attach_test())]}),
        tree=LandingTree(),
        review=True,
        roles=PROVING_ROLES,
        triggers=PROVING_TRIGGERS,
        task_checks=(LINT,),
        habitat_checkouts=HabitatCheckouts(copy.checkouts, LOCAL_MIRROR),
        parts={**parts, "verification": checking((LINT,), steps).verification},
    )
    await opened(session, ActivateSession(session="auth"))
    await send(session, RunTasks())
    await eventually(lambda: bool(replies))
    await session.close()

    assert [made for made in copy.checkouts.made if made[0].endswith("/proof-3")] == [
        (f"{CHECKOUTS}/{WORKSPACE}/proof-3", "c2")
    ]
    assert replies == [Reply("The test passed at c2, so it doesn't show the bug.", is_error=True)]


PROVER_COST = Usage(input_tokens=7, output_tokens=3, cost_usd=0.25)
NO_PROOFS = {
    "proven_test": 0,
    "proven_rule": 0,
    "unproven": 0,
    "not_applicable": 0,
    "over_cap": 0,
}


def review_spans(traced: Traced, role: str) -> list[dict[str, Any]]:
    spans = traced.spans(SpanName.REVIEW)
    named = (dict(read_attributes(span)) for span in spans)
    return [attributes for attributes in named if attributes["orbit.role"] == role]


def pick(attributes: dict[str, Any], prefix: str) -> dict[str, Any]:
    return {key: value for key, value in attributes.items() if key.startswith(prefix)}


async def test_a_proven_findings_prover_and_merge_pass_spans_record_its_proof() -> None:
    traced = Traced()
    replies: list[Reply] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    cast = Cast(
        {
            "Make it faster": [codes],
            f"as {BUGS}": [reports(("Crash on empty input", "normal", OTHER_KIND))],
            f"as {FIT}": [reports(MISFIT)],
            prove_cue("F1"): [attaches(copy, replies, attach_test())],
        }
    )
    session, launcher = proving_session(
        cast,
        claims_done,
        store=store,
        verification=checking((LINT,), steps),
        habitat_checkouts=HabitatCheckouts(copy.checkouts, LOCAL_MIRROR, copy.spec_copies),
        telemetry=traced.telemetry,
    )
    launcher.usages = [(Usage(),), (Usage(),), (Usage(),), (PROVER_COST,)]
    await run_through(session)

    [prover] = review_spans(traced, PROVER)
    assert pick(prover, "orbit.proof") == {
        "orbit.proof.lens": BUGS,
        "orbit.proof.finding_kind": OTHER_KIND,
        "orbit.proof.kind": "test",
        "orbit.proof.ending": "proven",
    }
    assert (prover["orbit.cost.usd"], prover["gen_ai.usage.input_tokens"]) == (0.25, 7)
    [merge] = review_spans(traced, REVIEWER)
    assert pick(merge, "orbit.proofs.") == {
        **{f"orbit.proofs.{BUGS}.{name}": count for name, count in NO_PROOFS.items()},
        f"orbit.proofs.{BUGS}.proven_test": 1,
        **{f"orbit.proofs.{FIT}.{name}": count for name, count in NO_PROOFS.items()},
        f"orbit.proofs.{FIT}.not_applicable": 1,
    }
    lenses = review_spans(traced, BUGS) + review_spans(traced, FIT)
    assert not [key for span in lenses for key in pick(span, "orbit.proof")]


RULE_PLACE = "src/app.py"
RULE_FILES = ("spec/lint/ruff.toml", "spec/lint/flag.py", "spec/lint/accept.py")
RUFF = ("ruff", "check", "--ignore-noqa", "--config", "spec/lint/ruff.toml")
FLAGS_PLACE = StepFailed(f"{RULE_PLACE}:1:1: B006", 1)


class RuleSteps(ProofSteps):
    """Proof steps as :class:`ProofSteps` runs them, but for a rule's own runs, which flag
    :data:`RULE_PLACE` over the project, flag the flag example and pass the accept example."""

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        rule_runs: dict[str, StepOutcome] = {
            "Rule over the project": FLAGS_PLACE,
            "Rule on its flag example": StepFailed("spec/lint/flag.py:1:1: B006", 1),
            "Rule on its accept example": StepPassed("ok"),
        }
        ran = rule_runs.get(step.name)
        return await super().__call__(step, root, place) if ran is None else ran


def attach_rule() -> dict[str, Any]:
    return {
        "finding": "F1",
        "kind": "rule",
        "files": list(RULE_FILES),
        "command": list(RUFF),
        "folder_command": list(RUFF),
        "place": RULE_PLACE,
    }


async def test_a_prover_and_merge_pass_spans_record_a_confirmed_rule_proof_as_a_rule() -> None:
    traced = Traced()
    replies: list[Reply] = []
    steps, copy, store = RuleSteps(FLAGS_PLACE), ProverCopy(), FakeStore()
    copy.changes = {path: "rule\n" for path in RULE_FILES}
    cast = Cast(
        {
            "Make it faster": [codes],
            f"as {BUGS}": [reports(("Crash on empty input", "normal", OTHER_KIND))],
            f"as {FIT}": [reports()],
            prove_cue("F1"): [attaches(copy, replies, attach_rule())],
        }
    )
    session, _ = proving_session(
        cast,
        claims_done,
        store=store,
        tree=TrackingTree((RULE_PLACE,)),
        verification=checking((LINT,), steps),
        habitat_checkouts=HabitatCheckouts(copy.checkouts, LOCAL_MIRROR, copy.spec_copies),
        telemetry=traced.telemetry,
    )
    await run_through(session)

    assert [reply.is_error for reply in replies] == [False]
    [prover] = review_spans(traced, PROVER)
    assert (prover["orbit.proof.kind"], prover["orbit.proof.ending"]) == ("rule", "proven")
    [merge] = review_spans(traced, REVIEWER)
    assert (
        merge[f"orbit.proofs.{BUGS}.proven_rule"],
        merge[f"orbit.proofs.{BUGS}.proven_test"],
    ) == (1, 0)


async def test_a_merge_pass_span_counts_unproven_findings_apart_from_those_over_the_cap() -> None:
    traced = Traced()
    found: tuple[Found, ...] = (
        ("Bug 1", "normal", OTHER_KIND),
        ("Bug 2", "normal", OTHER_KIND),
    )
    cast = Cast(
        {
            "Make it faster": [codes],
            f"as {BUGS}": [reports(*found)],
            f"as {FIT}": [reports()],
            prove_cue("F1"): [cannot_prove("F1")],
        }
    )
    session, _ = proving_session(
        cast,
        claims_done,
        review_limits=ReviewLimits(slots=1, proofs=1),
        telemetry=traced.telemetry,
    )
    await run_through(session)

    [prover] = review_spans(traced, PROVER)
    assert pick(prover, "orbit.proof") == {
        "orbit.proof.lens": BUGS,
        "orbit.proof.finding_kind": OTHER_KIND,
        "orbit.proof.ending": "unproven",
    }
    [merge] = review_spans(traced, REVIEWER)
    assert pick(merge, "orbit.proofs.") == {
        f"orbit.proofs.{BUGS}.{name}": count
        for name, count in (NO_PROOFS | {"unproven": 1, "over_cap": 1}).items()
    }


async def test_a_merge_pass_of_a_review_that_proved_nothing_records_no_proof_counts() -> None:
    traced = Traced()
    cast = Cast(
        {
            "Make it faster": [codes],
            f"as {BUGS}": [reports()],
            f"as {FIT}": [reports(MISFIT)],
        }
    )
    session, _ = proving_session(cast, claims_done, telemetry=traced.telemetry)
    await run_through(session)

    [merge] = review_spans(traced, REVIEWER)
    assert not pick(merge, "orbit.proof")
    assert review_spans(traced, PROVER) == []


class GatedStore(FakeStore):
    """A fake store whose proofs wait for :attr:`gate` before they're saved, once :attr:`saving`
    says a save has started."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.saving = asyncio.Event()

    async def save_proof(self, proof: Proof) -> int:
        self.saving.set()
        await self.gate.wait()
        return await super().save_proof(proof)


def ends_unproven_while_saving(
    copy: ProverCopy, hosts: list[WorkspaceHost], store: GatedStore
) -> Play:
    """F1's prover whose confirmed proof, while orbit saves it, the lane is told it can't prove."""

    async def prove(call: Call) -> TurnEndReason:
        lane = lane_of(hosts[0])
        attachment = ProofByTest("F1", (TEST_FILE,), PYTEST, folder_command=FOLDER_PYTEST)
        confirming = asyncio.ensure_future(lane.attach_proof("4", attachment, copy.fill()))
        await asyncio.wait_for(store.saving.wait(), 5)
        await lane.cannot_prove("4", CannotProve("F1", "Changed its mind."))
        store.gate.set()
        await confirming
        return "completed"

    return prove


async def test_a_proof_saved_after_its_finding_moved_on_is_recorded_unproven() -> None:
    traced = Traced()
    hosts: list[WorkspaceHost] = []
    steps, copy, store = ProofSteps(), ProverCopy(), GatedStore()
    prover = ends_unproven_while_saving(copy, hosts, store)
    session, _ = proof_session(prover, steps, copy, store, telemetry=traced.telemetry)
    hosts.append(session)
    await run_through(session)

    [prover_span] = review_spans(traced, PROVER)
    assert prover_span["orbit.proof.ending"] == "unproven"
    assert "orbit.proof.kind" not in prover_span
    [merge] = review_spans(traced, REVIEWER)
    assert pick(merge, f"orbit.proofs.{BUGS}.") == {
        f"orbit.proofs.{BUGS}.{name}": count
        for name, count in (NO_PROOFS | {"unproven": 1}).items()
    }


def proves_then_hangs(copy: ProverCopy, hosts: list[WorkspaceHost], proven: asyncio.Event) -> Play:
    """F1's prover whose proof orbit confirms, then hanging until stopped."""

    async def prove(call: Call) -> TurnEndReason:
        attachment = ProofByTest("F1", (TEST_FILE,), PYTEST, folder_command=FOLDER_PYTEST)
        await lane_of(hosts[0]).attach_proof("4", attachment, copy.fill())
        proven.set()
        return await hangs(call)

    return prove


async def test_a_prover_stopped_after_proving_and_run_again_ends_its_span_proven() -> None:
    traced, proven = Traced(), asyncio.Event()
    hosts: list[WorkspaceHost] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    cast = finding_one(proves_then_hangs(copy, hosts, proven))
    cast.plays[prove_cue("F1")].append(exits)
    session, _ = proving_session(
        cast,
        claims_done,
        store=store,
        verification=checking((LINT,), steps),
        habitat_checkouts=HabitatCheckouts(copy.checkouts, LOCAL_MIRROR, copy.spec_copies),
        telemetry=traced.telemetry,
    )
    hosts.append(session)
    await start(session)
    await asyncio.wait_for(proven.wait(), 10)
    lane = lane_of(session)
    await lane.stop()
    lane.kick()
    await asyncio.wait_for(settle(session), 10)
    await session.close()

    first, second = review_spans(traced, PROVER)
    for span in (first, second):
        assert (span["orbit.proof.ending"], span["orbit.proof.kind"]) == ("proven", "test")
    [merge] = review_spans(traced, REVIEWER)
    assert merge[f"orbit.proofs.{BUGS}.proven_test"] == 1


MARKER = "zebra-quartz-7"


def show_kept(store: FakeStore, finding: str = "F1") -> Awaitable[FindingShown]:
    return show_stored_finding(store, "session-1", ShowFinding(task_id="2", finding=finding))


async def test_a_proven_findings_body_note_and_proof_are_shown_once_its_review_is_over() -> None:
    replies: list[Reply] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    session, seen = proof_session(attaches(copy, replies, attach_test()), steps, copy, store)
    events = await run_through(session)

    [(_, _, note, _)] = notes(seen[0])
    [found] = board(events)[1].findings
    shown = await show_kept(store)
    assert read_reviews(store).groups == {}
    assert (found.proof_kind, found.proof_reason) == (TEST_PROOF, None)
    assert shown == FindingShown(
        task_id="2",
        finding="F1",
        body="Why.",
        note=note,
        proof=FindingProofState(
            kind=TEST_PROOF,
            files={TEST_FILE: TEST_TEXT},
            command=PYTEST,
            output=ASSERTED.output,
            state="confirmed",
            path=TEST_FILE,
        ),
    )


async def test_a_shown_proof_says_it_has_a_hidden_variant_whose_text_reaches_nothing_sent() -> None:
    replies: list[Reply] = []
    steps, copy, store = ProofSteps(), ProverCopy(), FakeStore()
    copy.changes[VARIANT_FILE] = f"def test_parse_boundary():\n    assert parse('{MARKER}')\n"
    attached = {**attach_test(), "hidden": [VARIANT_FILE]}
    session, _ = proof_session(attaches(copy, replies, attached), steps, copy, store)
    events = await run_through(session)

    shown = await show_kept(store)
    [kept] = store.finding_proofs.values()
    sent = [shown, *events, *store.logged]
    assert shown.hidden_variant
    assert MARKER in kept.hidden[VARIANT_FILE]
    assert not any(MARKER in message.model_dump_json() for message in sent)


async def test_an_unproven_findings_reason_is_shown_on_its_task_and_its_note_kept() -> None:
    store = FakeStore()
    session, _ = proving_session(finding_one(cannot_prove("F1")), claims_done, store=store)
    events = await run_through(session)

    [found] = board(events)[1].findings
    shown = await show_kept(store)
    assert (found.proof, found.proof_kind) == ("unproven", None)
    assert found.proof_reason == "The case can't happen."
    assert (shown.body, shown.note, shown.proof) == ("Why.", "The case can't happen.", None)


async def test_findings_details_the_store_fails_to_save_leave_the_review_carrying_on() -> None:
    store = FakeStore()
    store.finding_details_failure = "disk full"
    session, _ = proving_session(finding_one(cannot_prove("F1")), claims_done, store=store)
    events = await run_through(session)

    assert shown(board(events))[3:] == [
        (PROVER, "prove", "completed"),
        (REVIEWER, "merge", "completed"),
    ]
    assert proofs(board(events)[1]) == [("F1", "unproven")]
    assert store.finding_details == {}
