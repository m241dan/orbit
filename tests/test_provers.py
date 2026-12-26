import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

import pytest

from orbit.agent.application.ports import Reply, TreeFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.proving import CannotProve
from orbit.agent.domain.reviews import (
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
from orbit.agent.domain.tools import (
    CANNOT_PROVE,
)
from orbit.agent.domain.triggers import Trigger
from orbit.execution import ignore_change
from orbit.protocol import (
    CODER,
    FINAL_STATUSES,
    OTHER_KIND,
    PROVER,
    REVIEWER,
    STALE_DOCS_KIND,
    ActivateSession,
    Event,
    RemoveTask,
    Snapshot,
    TaskSpec,
    TaskState,
    TaskStatus,
    TurnEndReason,
)
from tests.agent_fakes import (
    LINT,
    ROLES,
    TRIGGERS,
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
    lane_of,
    read_reviews,
    send,
    session_for,
    settle,
    start,
)
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import LandingTree, SetSteps
from tests.session_builders import last_of, opened, saved, store_with
from tests.sleep_clocks import Waits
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
    tree.failures["tracked_files"] = TreeFailed("git ls-tree failed")


@pytest.mark.parametrize(
    ("change", "folder"),
    [(ignore_change, "spec"), (tracking_foreign_spec, "orbit-spec"), (failing_to_list, "spec")],
    ids=["no spec folder", "a spec folder not orbit's", "git can't list the files"],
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
