import pytest

from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.domain.batches import (
    RESHAPED,
    list_added,
    list_known_paths,
    start_batch,
    update_batch,
)
from orbit.agent.domain.refusals import Refused
from orbit.protocol import INVALID
from orbit.protocol.batches import (
    BatchSpec,
    BatchState,
    BatchSummary,
    BatchUpdate,
    RepoProgress,
    StageSpec,
)
from tests.batch_fakes import STAGES, progress, spec, summary

type Repos = tuple[RepoProgress, ...]

SHIP = StageSpec(title="Ship it", goal="Ship the fixes.", done="Each fix is merged.")


def _facts(*paths: str) -> dict[str, PathFacts]:
    return {path: PathFacts(kind="repository", resolved=path) for path in paths}


def _in_state(batch: BatchSummary, state: BatchState) -> BatchSummary:
    return batch.model_copy(update={"state": state})


def _staged(*stages: StageSpec, repos: tuple[str, ...] = ("/code/a",)) -> BatchSpec:
    return BatchSpec(name="bug-sweep", repos=repos, stages=stages)


def _update(batch: BatchSummary, new: BatchSpec, *starting: str) -> BatchSummary:
    paths = {*new.repos, *(repo.repo for repo in batch.repos)}
    return update_batch(batch, new, (), _facts(*paths), starting).batch


RUNNING = progress("/code/a", "running")
SERVED = progress("/code/a").model_copy(update={"workspace_id": "w1", "added": True})
FACTS = {
    **_facts("/code/a", "/code/b", "/code/c", "/code/x"),
    "/code/link": PathFacts("repository", "/code/a"),
}


@pytest.mark.parametrize(
    ("held", "entries", "repos", "counts"),
    [
        (
            (RUNNING, progress("/code/b"), progress("/code/x")),
            ("/code/b", "/code/c"),
            (RUNNING, progress("/code/b"), progress("/code/c")),
            BatchUpdate(added=1, dropped=1, kept=1),
        ),
        (
            (progress("/code/a"), progress("/code/b")),
            ("/code/b",),
            (progress("/code/b"),),
            BatchUpdate(added=0, dropped=1, kept=0),
        ),
        (
            (SERVED, progress("/code/b")),
            ("/code/b",),
            (SERVED, progress("/code/b")),
            BatchUpdate(added=0, dropped=0, kept=1),
        ),
        (
            (RUNNING,),
            ("/code/link",),
            (RUNNING, progress("/code/link", "failed", "in batch bug-sweep")),
            BatchUpdate(added=1, dropped=0, kept=0),
        ),
        (
            (progress("/code/a"),),
            ("/code/link",),
            (progress("/code/link"),),
            BatchUpdate(added=1, dropped=1, kept=0),
        ),
    ],
    ids=["started", "queued", "served", "another path to one held", "another path to one dropped"],
)
@pytest.mark.parametrize("state", ["running", "stopped"])
def test_an_update_keeps_what_started_drops_what_is_queued_and_appends_what_is_new(
    state: BatchState, held: Repos, entries: tuple[str, ...], repos: Repos, counts: BatchUpdate
) -> None:
    batch = _in_state(summary("bug-sweep", *held), state)

    started = update_batch(batch, spec("bug-sweep", *entries), (), FACTS, ())

    assert started.batch.repos == repos
    assert started.batch.spec.repos == tuple(repo.repo for repo in repos)
    assert started.batch.state == state
    assert started.update == counts


def test_a_queued_repository_being_started_is_kept_though_removed() -> None:
    batch = summary("bug-sweep", progress("/code/a"), progress("/code/b"))

    updated = _update(batch, spec("bug-sweep", "/code/b"), "/code/a")

    assert updated.repos == (progress("/code/a"), progress("/code/b"))


def test_a_workspace_held_by_a_repository_removed_stays_one_the_batch_added() -> None:
    batch = summary("bug-sweep", SERVED, progress("/code/b"))

    assert list_added(_update(batch, spec("bug-sweep", "/code/b"))) == ("w1",)


def test_parallel_and_hub_take_the_new_values() -> None:
    batch = summary("bug-sweep", progress("/code/a"))
    new = spec("bug-sweep", "/code/a").model_copy(update={"parallel": 9, "hub": "/code/hub"})

    updated = _update(batch, new)

    assert (updated.spec.parallel, updated.spec.hub) == (9, "/code/hub")


def test_an_entry_another_unfinished_batch_lists_is_appended_failed() -> None:
    other = summary("nightly", progress("/code/c"))
    batch = summary("bug-sweep", progress("/code/a"))
    facts = _facts("/code/a", "/code/c")

    updated = update_batch(
        batch, spec("bug-sweep", "/code/a", "/code/c"), (other,), facts, ()
    ).batch

    assert updated.repos[-1] == progress("/code/c", "failed", "in batch nightly")


def test_a_batch_started_anew_counts_no_update() -> None:
    started = start_batch(spec("bug-sweep", "/code/a"), (), _facts("/code/a"))

    assert started.update is None


def test_removing_a_stage_once_one_is_passed_is_refused() -> None:
    batch = summary("bug-sweep", progress("/code/a", "running", stage=1))

    with pytest.raises(Refused) as refused:
        _update(batch, _staged(STAGES[1]))

    assert (refused.value.code, refused.value.message) == (INVALID, RESHAPED)


def test_reordering_stages_once_a_repository_is_done_is_refused() -> None:
    batch = summary("bug-sweep", progress("/code/a", "done", stage=1))

    with pytest.raises(Refused) as refused:
        _update(batch, _staged(STAGES[1], STAGES[0]))

    assert refused.value.message == RESHAPED


def test_appending_a_stage_once_one_is_passed_queues_a_done_repository_at_it() -> None:
    batch = summary(
        "bug-sweep",
        progress("/code/a", "done", stage=1, phase=4),
        progress("/code/b", "running", stage=1, phase=2),
    )

    updated = _update(batch, _staged(*STAGES, SHIP, repos=("/code/a", "/code/b")))

    assert updated.repos == (
        progress("/code/a", stage=2),
        progress("/code/b", "running", stage=1, phase=2),
    )
    assert updated.spec.stages == (*STAGES, SHIP)


def test_changing_stage_text_once_one_is_passed_is_accepted() -> None:
    batch = summary("bug-sweep", progress("/code/a", "running", stage=1))
    retitled = STAGES[1].model_copy(update={"title": "Hunt bugs", "goal": "Hunt them."})

    updated = _update(batch, _staged(STAGES[0], retitled))

    assert updated.spec.stages == (STAGES[0], retitled)


def test_reordering_stages_before_any_is_passed_is_accepted() -> None:
    batch = summary("bug-sweep", progress("/code/a", "running"), progress("/code/b", "stuck"))

    updated = _update(batch, _staged(STAGES[1], STAGES[0], repos=("/code/a", "/code/b")))

    assert updated.spec.stages == (STAGES[1], STAGES[0])


def test_a_finished_batch_with_a_stage_appended_runs_again() -> None:
    batch = _in_state(summary("bug-sweep", progress("/code/a", "done", stage=1)), "finished")

    updated = _update(batch, _staged(*STAGES, SHIP))

    assert updated.state == "running"
    assert updated.repos == (progress("/code/a", stage=2),)


def test_a_finished_batch_with_nothing_left_to_do_stays_finished() -> None:
    batch = _in_state(summary("bug-sweep", progress("/code/a", "done", stage=1)), "finished")

    updated = _update(batch, _staged(*STAGES))

    assert updated.state == "finished"


def test_a_stopped_batch_updated_stays_stopped() -> None:
    batch = _in_state(summary("bug-sweep", progress("/code/a", "stuck")), "stopped")

    updated = _update(batch, spec("bug-sweep", "/code/a", "/code/b"))

    assert updated.state == "stopped"


def test_a_running_batch_left_with_only_settled_repositories_finishes() -> None:
    batch = summary("bug-sweep", progress("/code/a", "done", stage=1), progress("/code/b"))

    updated = _update(batch, _staged(*STAGES))

    assert updated.state == "finished"
    assert updated.repos == (progress("/code/a", "done", stage=1),)


def test_starting_a_name_kept_already_updates_that_batch() -> None:
    batch = summary("bug-sweep", progress("/code/a", "running"))
    other = summary("nightly", progress("/code/c"))
    facts = _facts("/code/a", "/code/b", "/code/c")

    updated = start_batch(spec("bug-sweep", "/code/b", "/code/c"), (batch, other), facts).batch

    assert updated.repos == (
        progress("/code/a", "running"),
        progress("/code/b"),
        progress("/code/c", "failed", "in batch nightly"),
    )


def test_starting_a_name_kept_already_with_a_broken_spec_is_refused() -> None:
    batch = summary("bug-sweep", progress("/code/a"))
    undone = StageSpec(title="Ship it", goal="Ship.")

    with pytest.raises(Refused) as refused:
        start_batch(_staged(undone), (batch,), _facts("/code/a"))

    assert refused.value.code == INVALID


def test_the_known_paths_add_the_path_entries_of_the_batch_named() -> None:
    running = summary("first", progress("/code/one"))
    finished = _in_state(
        summary("old", progress("/code/two", "done"), progress("https://example.com/x.git")),
        "finished",
    )

    assert list_known_paths((running, finished), "old") == ("/code/one", "/code/two")
    assert list_known_paths((running, finished), "first") == ("/code/one",)


def test_the_known_paths_are_the_held_paths_when_no_batch_has_that_name() -> None:
    running = summary("first", progress("/code/one"))

    assert list_known_paths((running,), "new") == ("/code/one",)
