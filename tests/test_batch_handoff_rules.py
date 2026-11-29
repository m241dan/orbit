"""The rules of a batch's handoffs to its hub: the prompt a stage's handoff makes, when a stage's
end queues it, how the queue is taken, and how the hub's tasks count as landed or failed."""

import pytest

from orbit.agent.domain.batches import (
    HubOpening,
    end_handing_off,
    fill_handoff,
    is_hub_needed,
    is_unlanded,
    is_unmerged,
    queue_handoff,
    queue_stage_handoff,
    refuse_handoff,
    settle_handoffs,
    settle_hub_task,
    settle_released,
    take_handoff,
    update_batch,
)
from orbit.protocol import (
    AUTO_DONE,
    AUTO_PHASE_CAP,
    AutoEnded,
    MergeResult,
    TaskMerged,
    TaskSpec,
    TaskState,
    TaskStatus,
)
from orbit.protocol.batches import BatchState, BatchSummary, HandoffCounts, StageSpec
from tests.batch_fakes import STAGES, progress, summary

HANDOFF = "Add {repo} at {path}: {summary}"


def hubbed(*handoffs: str | None, state: BatchState = "running") -> BatchSummary:
    """The batch ``bug-sweep`` over ``/code/one``, running its first stage, in ``state``, with
    the hub ``/code/hub`` and :data:`STAGES` handing off as ``handoffs`` says, in order."""
    batch = summary("bug-sweep", progress("/code/one", "running"))
    stages = tuple(
        stage.model_copy(update={"handoff": handoff})
        for stage, handoff in zip(STAGES, handoffs, strict=True)
    )
    spec = batch.spec.model_copy(update={"hub": "/code/hub", "stages": stages})
    return batch.model_copy(update={"spec": spec, "state": state})


def ended(outcome: str = AUTO_DONE, summary: str = "Fixed it.") -> AutoEnded:
    return AutoEnded(outcome=outcome, phases=2, summary=summary)


def task(task_id: str, status: TaskStatus) -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt="Add it."), status=status)


def stage(handoff: str | None) -> StageSpec:
    return StageSpec(title="Fix", goal="Fix it.", done="Fixed.", handoff=handoff)


VALUES = {"repo": "/code/one", "path": "/srv/one", "summary": "Fixed it."}


@pytest.mark.parametrize(
    ("handoff", "prompt"),
    [
        (HANDOFF, "Add /code/one at /srv/one: Fixed it."),
        ("Note {{repo}} as {repo}.", "Note {repo} as /code/one."),
        ("Plain text.", "Plain text."),
        ("{summary}", "Fixed it."),
        ("{} and {repo}", " and /code/one"),
    ],
)
def test_a_handoff_is_filled_with_its_placeholders_and_single_braces(
    handoff: str, prompt: str
) -> None:
    assert fill_handoff(stage(handoff), VALUES) == prompt


def test_a_stage_without_a_handoff_or_with_a_blank_one_makes_no_prompt() -> None:
    assert fill_handoff(stage(None), VALUES) is None
    assert fill_handoff(stage("  {summary} "), {**VALUES, "summary": ""}) is None


def test_a_stage_ending_done_queues_its_filled_handoff() -> None:
    batch = queue_stage_handoff(hubbed(HANDOFF, None), "/code/one", ended(), "/srv/one")

    assert batch.handoff_queue == ("Add /code/one at /srv/one: Fixed it.",)
    assert batch.handoffs == HandoffCounts(queued=1)


def test_handoffs_queue_in_the_order_their_stages_end() -> None:
    first = queue_handoff(hubbed(HANDOFF, None), "first")
    second = queue_handoff(first, "second")

    assert second.handoff_queue == ("first", "second")
    assert second.handoffs.queued == 2


def test_a_stuck_stage_ending_done_queues_its_handoff_too() -> None:
    batch = hubbed(HANDOFF, None).model_copy(update={"repos": (progress("/code/one", "stuck"),)})

    assert queue_stage_handoff(batch, "/code/one", ended(), "/srv/one").handoffs.queued == 1


@pytest.mark.parametrize(
    ("batch", "entry", "event"),
    [
        (hubbed(HANDOFF, None), "/code/one", ended(AUTO_PHASE_CAP)),
        (hubbed(None, HANDOFF), "/code/one", ended()),
        (hubbed(HANDOFF, None), "/code/other", ended()),
        (summary("bug-sweep", progress("/code/one", "running")), "/code/one", ended()),
        (
            hubbed(HANDOFF, None).model_copy(update={"repos": (progress("/code/one"),)}),
            "/code/one",
            ended(),
        ),
        (
            hubbed(HANDOFF, None).model_copy(
                update={"repos": (progress("/code/one", "running", stage=2),)}
            ),
            "/code/one",
            ended(),
        ),
    ],
    ids=["not-done", "no-handoff", "unknown", "no-hub", "queued", "past-stages"],
)
def test_a_stage_end_that_hands_nothing_off_leaves_the_batch_as_it_is(
    batch: BatchSummary, entry: str, event: AutoEnded
) -> None:
    assert queue_stage_handoff(batch, entry, event, "/srv/one") == batch


def test_ending_a_stage_queues_its_handoff_and_moves_the_repository_on() -> None:
    batch = end_handing_off(hubbed(HANDOFF, None), "/code/one", ended(), "/srv/one")

    assert batch.handoffs.queued == 1
    assert (batch.repos[0].stage, batch.repos[0].state) == (1, "running")


def test_taking_a_handoff_drops_it_from_the_queue_and_notes_its_task() -> None:
    queued = queue_handoff(queue_handoff(hubbed(HANDOFF, None), "first"), "second")

    taken = take_handoff(queued, "t1")

    assert taken.handoff_queue == ("second",)
    assert taken.handoff_tasks == ("t1",)
    assert taken.handoffs == HandoffCounts(queued=1)


def test_taking_a_handoff_whose_task_is_unknown_notes_no_task() -> None:
    taken = take_handoff(queue_handoff(hubbed(HANDOFF, None), "first"), None)

    assert (taken.handoff_queue, taken.handoff_tasks) == ((), ())


def test_a_refused_handoff_is_dropped_and_counted_failed() -> None:
    refused = refuse_handoff(queue_handoff(hubbed(HANDOFF, None), "first"))

    assert refused.handoff_queue == ()
    assert refused.handoffs == HandoffCounts(failed=1)


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        ("completed", "landed"),
        ("gave_up", "failed"),
        ("unverified", "failed"),
        ("error", "failed"),
        ("cancelled", "failed"),
        ("pending", None),
        ("running", None),
        ("verifying", None),
    ],
)
def test_a_hub_task_settles_by_its_status(status: TaskStatus, outcome: str | None) -> None:
    assert settle_hub_task(task("t1", status), (), ()) == outcome


def test_a_completed_hub_task_whose_merge_did_not_land_failed() -> None:
    assert settle_hub_task(task("t1", "completed"), {"t1"}, ()) == "failed"


@pytest.mark.parametrize(
    ("merge", "outcome"),
    [
        ("merged", "landed"),
        ("rebased", "landed"),
        ("conflict", "failed"),
        ("blocked", "failed"),
        ("detached", "failed"),
    ],
)
def test_a_completed_hub_task_settles_by_its_own_merge_whatever_merges_were_heard(
    merge: MergeResult, outcome: str
) -> None:
    merged = task("t1", "completed").model_copy(update={"merge": merge})

    assert settle_hub_task(merged, (), ()) == outcome
    assert settle_hub_task(merged, None, ()) == outcome


def test_a_completed_hub_task_whose_merge_is_unknown_has_not_settled() -> None:
    assert settle_hub_task(task("t1", "completed"), None, ()) is None


def test_a_failed_hub_task_settles_failed_though_merges_are_unknown() -> None:
    assert settle_hub_task(task("t1", "gave_up"), None, ()) == "failed"


def test_settling_with_merges_unknown_keeps_a_completed_task_noted_till_they_are() -> None:
    batch = hubbed(HANDOFF, None).model_copy(update={"handoff_tasks": ("t1",)})
    tasks = (task("t1", "completed"),)

    held = settle_handoffs(batch, tasks, None, ())
    settled = settle_handoffs(held, tasks, {"t1"}, ())

    assert held.handoffs == HandoffCounts()
    assert held.handoff_tasks == ("t1",)
    assert settled.handoffs == HandoffCounts(failed=1)
    assert settled.handoff_tasks == ()


@pytest.mark.parametrize(
    ("status", "unlanded", "outcome"),
    [
        ("completed", (), None),
        ("completed", ("t1",), None),
        ("gave_up", (), "failed"),
        ("cancelled", (), "failed"),
    ],
)
def test_a_hub_task_whose_work_waits_to_merge_settles_only_if_it_failed(
    status: TaskStatus, unlanded: tuple[str, ...], outcome: str | None
) -> None:
    assert settle_hub_task(task("t1", status), unlanded, {"t1"}) == outcome


@pytest.mark.parametrize(
    ("result", "unlanded"),
    [
        ("merged", False),
        ("rebased", False),
        ("conflict", True),
        ("blocked", True),
        ("detached", True),
    ],
)
def test_a_merge_is_unlanded_unless_it_merged_or_rebased(
    result: MergeResult, unlanded: bool
) -> None:
    assert is_unlanded(TaskMerged(task_id="t1", result=result)) is unlanded


def test_settling_counts_the_ended_tasks_handed_off_and_forgets_them() -> None:
    batch = hubbed(HANDOFF, None).model_copy(update={"handoff_tasks": ("t1", "t2", "t3", "t4")})
    tasks = (
        task("t1", "completed"),
        task("t2", "gave_up"),
        task("t3", "running"),
        task("t4", "completed"),
        task("other", "completed"),
    )

    settled = settle_handoffs(batch, tasks, {"t4"}, ())

    assert settled.handoffs == HandoffCounts(landed=1, failed=2)
    assert settled.handoff_tasks == ("t3",)


def test_settling_with_nothing_ended_leaves_the_batch_as_it_is() -> None:
    batch = hubbed(HANDOFF, None).model_copy(update={"handoff_tasks": ("t1",)})

    assert settle_handoffs(batch, (task("t1", "running"),), (), ()) is batch


def test_settling_keeps_a_completed_task_noted_while_its_work_waits_to_merge() -> None:
    batch = hubbed(HANDOFF, None).model_copy(update={"handoff_tasks": ("t1", "t2")})
    tasks = (task("t1", "completed"), task("t2", "completed"))

    settled = settle_handoffs(batch, tasks, (), {"t1"})

    assert settled.handoffs == HandoffCounts(landed=1)
    assert settled.handoff_tasks == ("t1",)


@pytest.mark.parametrize(
    ("unlanded", "counts"),
    [
        ((), HandoffCounts(landed=1)),
        (("t1",), HandoffCounts(failed=1)),
    ],
)
def test_a_task_whose_waiting_work_is_released_counts_as_its_merge_went(
    unlanded: tuple[str, ...], counts: HandoffCounts
) -> None:
    batch = hubbed(HANDOFF, None).model_copy(update={"handoff_tasks": ("t1", "t2")})

    settled = settle_released(batch, {"t1", "other"}, unlanded)

    assert settled.handoffs == counts
    assert settled.handoff_tasks == ("t2",)


def test_releasing_work_of_no_task_handed_off_leaves_the_batch_as_it_is() -> None:
    batch = hubbed(HANDOFF, None).model_copy(update={"handoff_tasks": ("t1",)})

    assert settle_released(batch, {"other"}, ()) is batch


def opened_with(
    state: BatchState = "running",
    queue: tuple[str, ...] = (),
    tasks: tuple[str, ...] = (),
    hub: str | None = "/code/hub",
) -> BatchSummary:
    batch = hubbed(HANDOFF, None, state=state)
    spec = batch.spec.model_copy(update={"hub": hub})
    return batch.model_copy(update={"spec": spec, "handoff_queue": queue, "handoff_tasks": tasks})


@pytest.mark.parametrize(
    ("batch", "opening", "needed"),
    [
        (opened_with(), "unopened", True),
        (opened_with(), "opened", False),
        (opened_with(queue=("a",)), "opened", True),
        (opened_with(state="finished", queue=("a",)), "opened", True),
        (opened_with(state="finished"), "unopened", False),
        (opened_with(state="finished", tasks=("t1",)), "unopened", True),
        (opened_with(state="finished", tasks=("t1",)), "opened", False),
        (opened_with(state="stopped", queue=("a",)), "unopened", False),
        (opened_with(hub=None), "unopened", False),
    ],
)
def test_a_hub_is_opened_while_it_has_handoffs_to_add_or_count(
    batch: BatchSummary, opening: HubOpening, needed: bool
) -> None:
    assert is_hub_needed(batch, opening) is needed


def test_updating_a_batch_keeps_its_handoffs() -> None:
    batch = take_handoff(queue_handoff(queue_handoff(hubbed(HANDOFF, None), "a"), "b"), "t1")

    updated = update_batch(batch, batch.spec, (), {}, ()).batch

    assert (updated.handoffs, updated.handoff_queue, updated.handoff_tasks) == (
        HandoffCounts(queued=1),
        ("b",),
        ("t1",),
    )


def test_a_stored_batch_without_handoffs_loads_with_zero_counts() -> None:
    record = summary("bug-sweep", progress("/code/one")).model_dump(mode="json")
    for field in ("handoffs", "handoff_queue", "handoff_tasks"):
        del record[field]

    batch = BatchSummary.model_validate(record)

    assert batch.handoffs == HandoffCounts(queued=0, landed=0, failed=0)
    assert (batch.handoff_queue, batch.handoff_tasks) == ((), ())


@pytest.mark.parametrize(
    ("result", "unmerged"),
    [
        ("merged", False),
        ("rebased", True),
        ("conflict", True),
        ("blocked", True),
        ("detached", True),
    ],
)
def test_a_merge_is_unmerged_unless_it_merged(result: MergeResult, unmerged: bool) -> None:
    assert is_unmerged(TaskMerged(task_id="t1", result=result)) is unmerged
