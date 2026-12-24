import pytest

from orbit.agent.domain.batches import has_running_repo, pick_live, track_running
from orbit.protocol.batches import BatchState, BatchSummary, RepoProgress
from tests.batch_fakes import progress, summary


def batch(
    name: str,
    state: BatchState,
    *repos: RepoProgress,
    handoff_queue: tuple[str, ...] = (),
    handoff_tasks: tuple[str, ...] = (),
) -> BatchSummary:
    return summary(name, *(repos or (progress("/code/one", "done"),))).model_copy(
        update={"state": state, "handoff_queue": handoff_queue, "handoff_tasks": handoff_tasks}
    )


@pytest.mark.parametrize(
    ("kept", "live"),
    [
        (batch("a", "running"), True),
        (batch("a", "stopped"), True),
        (batch("a", "finished"), False),
        (batch("a", "finished", handoff_queue=("Land it.",)), True),
        (batch("a", "finished", handoff_tasks=("t1",)), True),
    ],
)
def test_a_finished_batch_with_nothing_left_for_its_hub_is_skipped_as_not_live(
    kept: BatchSummary, live: bool
) -> None:
    assert pick_live((kept,)) == ((kept,) if live else ())


def test_the_live_batches_are_picked_in_the_order_kept() -> None:
    first, finished, last = batch("a", "stopped"), batch("b", "finished"), batch("c", "running")
    assert pick_live((first, finished, last)) == (first, last)


@pytest.mark.parametrize(
    ("repos", "running"),
    [
        ((progress("/code/one", "running"), progress("/code/two")), True),
        ((progress("/code/one", "stuck"), progress("/code/two", "waiting")), False),
    ],
)
def test_a_batch_has_a_running_repository_only_while_one_runs(
    repos: tuple[RepoProgress, ...], running: bool
) -> None:
    assert has_running_repo(batch("a", "stopped", *repos)) is running


@pytest.mark.parametrize(
    ("before", "state", "after"),
    [
        (frozenset(), "running", frozenset({"a"})),
        (frozenset({"a", "b"}), "running", frozenset({"a", "b"})),
        (frozenset({"a", "b"}), "done", frozenset({"b"})),
        (frozenset({"b"}), "done", frozenset({"b"})),
    ],
)
def test_the_batches_running_a_repository_track_each_batch_kept(
    before: frozenset[str], state: str, after: frozenset[str]
) -> None:
    kept = batch("a", "running", progress("/code/one", "running" if state == "running" else "done"))
    assert track_running(before, kept) == after
