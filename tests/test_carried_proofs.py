import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from orbit.agent.application.carried_proofs import land_proofs, read_carried_proofs
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import StoreFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.proofs import (
    Proof,
    ProofsUnread,
    StoredProof,
    word_carried_proofs_unread,
    word_proofs_unlanded,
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
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.triggers import Trigger
from orbit.execution.pending import PendingWrites
from orbit.protocol import (
    CODER,
    OTHER_KIND,
    PROVER,
    REVIEWER,
    SCENARIO_WRITER,
    STORAGE_FAILED,
    ActivateSession,
    CommandRefused,
    ErrorOccurred,
    Event,
    ResumeStorage,
    RunTasks,
    TaskSpec,
    TaskState,
    TurnEndReason,
)
from orbit.tracing import use_span
from tests.agent_fakes import (
    ACCEPTED,
    ROLES,
    TRIGGERS,
    Call,
    FakeStore,
    Ticks,
    board_of,
    build_host,
    build_lens,
    claims_done,
    desk_for,
    events_until,
    halt_of,
    outcome_of,
    send,
)
from tests.habitat_fakes import EventSpan, FakeCheckouts
from tests.habitat_path import LOCAL_HABITATS, LOCAL_MIRROR
from tests.merge_hold_helpers import LandingTree
from tests.scenario_helpers import SCENARIO
from tests.session_builders import opened, saved, store_with
from tests.waiting import eventually, pause_for

BUGS = "bugs-reviewer"
SESSION = "auth"
ROLES_PROVING = {**ROLES, BUGS: build_lens(blocking=True).model_copy(update={"provable": True})}
MERGE = Trigger(
    on="reviews_finished", role=REVIEWER, prompt="{title}\n\n{findings}", when={"findings": "some"}
)
TRIGGERS_MERGING = {
    **TRIGGERS,
    **{
        name: TRIGGERS[name].model_copy(update={"enabled": False})
        for name in ("review", "merge-pass")
    },
    "merge": MERGE,
}

TEST_FILE = "spec/bug-regression/test_parse.py"
PROOF = Proof(
    session_id=SESSION,
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={TEST_FILE: "def test_parse():\n    assert parse('') == 3\n"},
    command=("uv", "run", "pytest", TEST_FILE),
    place=None,
    note="the hidden note",
    output="the hidden output",
    at=datetime(2026, 3, 14, tzinfo=UTC),
)
CARRIED = (
    "This task carries proofs that must pass before it lands; Orbit runs them and they're"
    f" read-only:\n- F1 (test): {TEST_FILE}, run with uv run pytest {TEST_FILE}"
)

JOB = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))
PROVEN = Finding(
    id="F1",
    role=BUGS,
    title="Crash on empty input",
    body="Why.",
    severity="normal",
    kind=OTHER_KIND,
    reported_in="2",
    proof="proven",
    prover="3",
)
UNPROVEN = replace(PROVEN, id="F2", title="Slow on big input", proof="unproven", prover=None)


def merging_tasks() -> tuple[TaskState, ...]:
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
        status="completed",
        origin="prove",
        queued_as="review",
    )
    return done, lens, proving


MERGING_LANE = LaneSnapshot(
    planner=PlannerSnapshot(next_batch=2, batches={"batch-1": BatchSnapshot(round=1, cap=5)}),
    jobs={"2": JOB, "3": JOB},
    batches={"2": "batch-1", "3": "batch-1"},
    groups={
        "batch-1": ReviewGroup(
            JOB,
            lenses=("2",),
            ended=("2",),
            findings=(PROVEN, UNPROVEN),
            stage="merging",
            provers=("3",),
        )
    },
)


def noting(briefs: dict[str, str]) -> Any:
    """An agent noting its brief under its prompt's first line, then giving up."""

    async def note(call: Call) -> TurnEndReason:
        brief = (await call("get_task")).text
        briefs[brief.split("\n")[0]] = brief
        await call("give_up", reason="Only looking.")
        return "completed"

    return note


async def files_both(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("suggest_task", title="Fix the crash", prompt="Fix it.", findings=["F1", "F2"])
    await call("complete_task", summary="1 task from 2 findings")
    return "completed"


def merging_session(store: FakeStore, briefs: dict[str, str]) -> WorkspaceHost:
    store.saved = [saved(SESSION, *merging_tasks(), reviews=MERGING_LANE)]
    session, _ = build_host(
        noting(briefs),
        reviewers=[files_both, claims_done],
        tree=LandingTree(),
        review=True,
        roles=ROLES_PROVING,
        triggers=TRIGGERS_MERGING,
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR),
        parts={"store": store, "clock": Ticks(), "new_id": lambda: "session-1"},
    )
    return session


def tasks_of(store: FakeStore) -> list[tuple[str, str | None]]:
    return [(proof.finding, proof.task) for proof in store.finding_proofs.values()]


async def test_a_merge_pass_filing_proven_and_unproven_findings_gives_the_proof_its_task() -> None:
    store, briefs = FakeStore(), dict[str, str]()
    await store.save_proof(PROOF)
    await store.save_proof(replace(PROOF, finding="F2", state="confirmed"))
    await store.save_proof(replace(PROOF, batch="batch-0"))
    session = merging_session(store, briefs)
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: "Fix the crash" in briefs)
    await session.close()

    assert tasks_of(store) == [("F1", "5"), ("F2", None), ("F1", None)]
    assert board_of(session).get("5").task.role == CODER
    assert briefs["Fix the crash"].startswith(f"Fix the crash\n\nFix it.\n\n{CARRIED}\n\n")
    assert "hidden" not in briefs["Fix the crash"]


async def test_a_store_failing_to_give_the_proof_its_task_halts_the_session_and_files_it() -> None:
    store, briefs = FakeStore(), dict[str, str]()
    await store.save_proof(PROOF)
    store.proof_task_failure = "disk full"
    session = merging_session(store, briefs)
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: halt_of(session).halted)
    await session.close()

    assert tasks_of(store) == [("F1", None)]
    assert board_of(session).get("5").task.prompt == "Fix the crash\n\nFix it."


async def test_a_task_filed_while_its_proofs_write_is_held_is_briefed_with_them() -> None:
    store, briefs = FakeStore(), dict[str, str]()
    await store.save_proof(PROOF)
    gate = store.proof_task_gate = asyncio.Event()
    session = merging_session(store, briefs)
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: store.proof_task_writes == 1 and board_of(session).find("5"))
    await send(session, RunTasks())
    await pause_for(0.05, why="let the filed task reach get_task if it could")
    held = dict(briefs)
    gate.set()
    await eventually(lambda: "Fix the crash" in briefs)
    await session.close()

    assert "Fix the crash" not in held
    assert briefs["Fix the crash"].startswith(f"Fix the crash\n\nFix it.\n\n{CARRIED}\n\n")


def is_storage_failure(event: Event) -> bool:
    return isinstance(event, ErrorOccurred) and event.code == STORAGE_FAILED


async def halted_filing(store: FakeStore, briefs: dict[str, str]) -> WorkspaceHost:
    await store.save_proof(PROOF)
    store.proof_task_failure = "disk full"
    session = merging_session(store, briefs)
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await events_until(session, is_storage_failure)
    await eventually(lambda: board_of(session).find("5") is not None)
    await eventually(lambda: not halt_of(session)._halting)
    return session


async def test_resuming_a_halt_gives_a_filed_proof_its_task_before_the_task_runs() -> None:
    store, briefs = FakeStore(), dict[str, str]()
    session = await halted_filing(store, briefs)
    store.proof_task_failure = None

    assert (await outcome_of(session, ResumeStorage()))[-1].payload == ACCEPTED
    assert "Fix the crash" not in briefs
    assert [stored.proof.finding for stored in await store.list_task_proofs(SESSION, ("5",))] == [
        "F1"
    ]
    await send(session, RunTasks())
    await eventually(lambda: "Fix the crash" in briefs)
    await session.close()

    assert briefs["Fix the crash"].startswith(f"Fix the crash\n\nFix it.\n\n{CARRIED}\n\n")


async def test_resuming_while_the_proofs_still_cant_be_given_their_task_names_them() -> None:
    store, briefs = FakeStore(), dict[str, str]()
    session = await halted_filing(store, briefs)
    store.proof_task_failure = "still full"

    refusal = (await outcome_of(session, ResumeStorage()))[-1].payload
    await session.close()

    assert isinstance(refusal, CommandRefused) and refusal.code == STORAGE_FAILED
    assert "saving the finding proofs" in refusal.message and "still full" in refusal.message
    assert halt_of(session).halted
    assert tasks_of(store) == [("F1", None)]


async def test_resuming_a_halt_without_proven_filings_gives_no_proof_a_task() -> None:
    store, briefs = FakeStore(), dict[str, str]()
    await store.save_proof(PROOF)
    session = merging_session(store, briefs)
    await opened(session, ActivateSession(session=SESSION))
    halt_of(session).fail(FailedWrite.EVENT_LOG, StoreFailed("disk full"))
    await events_until(session, is_storage_failure)
    await eventually(lambda: not halt_of(session)._halting)

    assert (await outcome_of(session, ResumeStorage()))[-1].payload == ACCEPTED
    await session.close()

    assert store.proof_task_writes == 0


def filed_lane() -> LaneSnapshot:
    group = MERGING_LANE.groups["batch-1"]
    findings = (
        replace(PROVEN, outcome="filed", task="5"),
        replace(UNPROVEN, outcome="dismissed", reason="Not worth it."),
    )
    return MERGING_LANE.model_copy(
        update={"groups": {"batch-1": replace(group, findings=findings)}}
    )


def restored_session(store: FakeStore, briefs: dict[str, str], **proving: Any) -> WorkspaceHost:
    session, _ = build_host(
        noting(briefs),
        tree=LandingTree(),
        review=True,
        roles=ROLES_PROVING,
        triggers=TRIGGERS_MERGING,
        parts={"store": store, "clock": Ticks(), "new_id": lambda: "session-1"},
        **proving,
    )
    return session


async def save_filed(store: FakeStore) -> None:
    fix = TaskState(id="5", task=TaskSpec(prompt="Fix the crash\n\nFix it."))
    store.saved = [saved(SESSION, *merging_tasks(), fix, reviews=filed_lane())]
    await store.save_proof(PROOF)
    await store.save_proof(replace(PROOF, finding="F2"))


async def test_proofs_of_a_task_filed_before_a_restart_are_given_it_and_carried() -> None:
    store, briefs = FakeStore(), dict[str, str]()
    await save_filed(store)
    checkouts = HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR)
    session = restored_session(store, briefs, habitat_checkouts=checkouts)
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: "Fix the crash" in briefs)
    await session.close()

    assert tasks_of(store) == [("F1", "5"), ("F2", None)]
    assert briefs["Fix the crash"].startswith(f"Fix the crash\n\nFix it.\n\n{CARRIED}\n\n")


async def test_a_restart_without_proof_runs_gives_no_proof_a_task() -> None:
    store = FakeStore()
    await save_filed(store)
    session = restored_session(store, {}, habitats=LOCAL_HABITATS)
    await opened(session, ActivateSession(session=SESSION))
    await session.close()

    assert tasks_of(store) == [("F1", None), ("F2", None)]


def chained_tasks() -> tuple[TaskState, ...]:
    return (
        TaskState(id="5", task=TaskSpec(prompt="Fix the crash."), status="error"),
        TaskState(id="6", task=TaskSpec(prompt="Fix the crash again."), fixes="5"),
        TaskState(id="7", task=TaskSpec(prompt="Add a flag.")),
    )


async def test_a_fallback_fix_carries_the_proofs_of_the_task_it_fixes_and_others_none() -> None:
    store, briefs = store_with(saved(SESSION, *chained_tasks())), dict[str, str]()
    await store.save_proof(replace(PROOF, task="5"))
    session, _ = build_host(
        *[noting(briefs)] * 3,
        tree=LandingTree(),
        parts={"store": store, "clock": Ticks(), "new_id": lambda: "session-1"},
    )
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: len(briefs) == 3)
    await session.close()

    assert briefs["Fix the crash."].startswith(f"Fix the crash.\n\n{CARRIED}\n\n")
    assert briefs["Fix the crash again."].startswith(f"Fix the crash again.\n\n{CARRIED}\n\n")
    assert "carries proofs" not in briefs["Add a flag."]


async def test_proofs_that_cant_be_read_are_read_as_unread_worded_and_recorded_on_the_span() -> (
    None
):
    store = FakeStore()
    await store.save_proof(replace(PROOF, task="5"))
    store.proof_task_read_failure = "database is locked"
    tasks = {state.id: state for state in chained_tasks()}

    with use_span(EventSpan("request")) as span:
        carried = await read_carried_proofs(store, PendingWrites[str](), SESSION, tasks.get, "6")

    reason = word_carried_proofs_unread("6", "database is locked")
    assert carried == ProofsUnread(reason)
    assert (span.errors, span.events) == ([reason], [])


async def test_the_desk_takes_unread_proofs_as_none_recording_nothing_more() -> None:
    desk = desk_for(collect(list[Event]()))

    async def read_none(task_id: str) -> ProofsUnread:
        return ProofsUnread("database is locked")

    desk.carried_proofs = read_none
    with use_span(EventSpan("request")) as span:
        carried = await desk.collect_carried_proofs("6")

    assert carried == ()
    assert (span.errors, span.events) == ([], [])


async def test_a_task_whose_proofs_cant_be_read_runs_carrying_none() -> None:
    store, briefs = store_with(saved(SESSION, *chained_tasks())), dict[str, str]()
    await store.save_proof(replace(PROOF, task="5"))
    store.proof_task_read_failure = "database is locked"
    session, _ = build_host(
        *[noting(briefs)] * 3,
        tree=LandingTree(),
        parts={"store": store, "clock": Ticks(), "new_id": lambda: "session-1"},
    )
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: len(briefs) == 3)
    await session.close()

    assert briefs["Fix the crash."].startswith("Fix the crash.")
    assert not any("carries proofs" in brief for brief in briefs.values())


async def test_the_proofs_carried_are_those_of_the_task_and_the_tasks_it_fixes() -> None:
    store = FakeStore()
    await store.save_proof(replace(PROOF, task="5"))
    await store.save_proof(replace(PROOF, task="7"))
    tasks = {state.id: state for state in chained_tasks()}

    carried = await read_carried_proofs(store, PendingWrites[str](), SESSION, tasks.get, "6")

    assert carried == (StoredProof(id=1, proof=replace(PROOF, task="5")),)


async def test_landing_proofs_sets_each_of_them_landed() -> None:
    store, events = FakeStore(), list[Event]()
    first = await store.save_proof(PROOF)
    second = await store.save_proof(replace(PROOF, finding="F2"))
    kept = [StoredProof(first, PROOF), StoredProof(second, PROOF)]

    await land_proofs(store, collect(events), kept)

    assert [proof.state for proof in store.finding_proofs.values()] == ["landed", "landed"]
    assert events == []


async def test_proofs_that_cant_be_set_landed_stay_confirmed_and_the_failure_is_told() -> None:
    store, events = FakeStore(), list[Event]()
    proof_id = await store.save_proof(PROOF)
    store.proof_state_failure = "disk full"

    await land_proofs(store, collect(events), [StoredProof(proof_id, PROOF)])

    message = word_proofs_unlanded("disk full")
    assert events == [ErrorOccurred(code=STORAGE_FAILED, message=message)]
    assert store.finding_proofs[proof_id].state == "confirmed"


def collect(events: list[Event]) -> Callable[[Event], Awaitable[None]]:
    async def publish(event: Event) -> None:
        events.append(event)

    return publish


async def test_a_filed_test_proof_in_a_session_with_a_scenario_queues_a_writer_from_it() -> None:
    store, briefs = FakeStore(), dict[str, str]()
    await store.save_proof(PROOF)
    await store.add_scenario(replace(SCENARIO, session_id=SESSION))
    session = merging_session(store, briefs)
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: "Fix the crash" in briefs)
    await session.close()

    [writer] = [state for state in board_of(session).tasks if state.task.role == SCENARIO_WRITER]
    assert writer.task.prompt.startswith(
        "Start a hidden scenario from finding F1: Crash on empty input\n\nWhy.\n\n"
        f"The proof's visible test: {TEST_FILE}\n\nThe fix task: 5\n\n"
    )
