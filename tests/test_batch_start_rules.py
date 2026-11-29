"""The rules of starting a batch beside the batches kept: each repository queued once, and
failed when a batch not finished, running or stopped, lists it, naming the earliest."""

from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.domain.batches import start_batch
from orbit.protocol.batches import BatchState, BatchSummary
from tests.batch_fakes import progress, spec, summary


def _facts(*paths: str) -> dict[str, PathFacts]:
    return {path: PathFacts(kind="repository", resolved=path) for path in paths}


def _in_state(batch: BatchSummary, state: BatchState) -> BatchSummary:
    return batch.model_copy(update={"state": state})


def test_an_entry_listed_twice_is_queued_once() -> None:
    started = start_batch(spec("sweep", "/code/one", "/code/one"), (), _facts("/code/one"))

    assert started.repos == (progress("/code/one"),)
    assert started.spec.repos == ("/code/one",)


def test_a_symlink_to_an_entry_listed_before_it_is_dropped() -> None:
    facts = {**_facts("/code/one"), "/link": PathFacts(kind="repository", resolved="/code/one")}

    started = start_batch(spec("sweep", "/code/one", "/link"), (), facts)

    assert started.repos == (progress("/code/one"),)


def test_a_stopped_batch_holds_its_repositories() -> None:
    stopped = _in_state(summary("paused", progress("/code/one", "stuck")), "stopped")

    started = start_batch(spec("sweep", "/code/one"), (stopped,), _facts("/code/one"))

    assert started.repos == (progress("/code/one", "failed", "in batch paused"),)


def test_a_finished_batch_frees_its_repositories() -> None:
    finished = _in_state(summary("old", progress("/code/one", "done")), "finished")

    started = start_batch(spec("sweep", "/code/one"), (finished,), _facts("/code/one"))

    assert started.repos == (progress("/code/one"),)


def test_an_entry_two_unfinished_batches_list_names_the_earlier() -> None:
    earlier = summary("first", progress("/code/one"))
    later = _in_state(
        summary("second", progress("/code/one", "failed", "in batch first")), "stopped"
    )

    started = start_batch(spec("sweep", "/code/one"), (earlier, later), _facts("/code/one"))

    assert started.repos == (progress("/code/one", "failed", "in batch first"),)
