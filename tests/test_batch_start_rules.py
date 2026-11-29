"""The rules of starting a batch beside the batches kept: each repository queued once, and
failed when a batch not finished, running or stopped, lists it, naming the earliest."""

from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.domain.batches import list_held_paths, start_batch
from orbit.protocol.batches import BatchState, BatchSummary
from tests.batch_fakes import progress, spec, summary


def _facts(*paths: str) -> dict[str, PathFacts]:
    return {path: PathFacts(kind="repository", resolved=path) for path in paths}


def _in_state(batch: BatchSummary, state: BatchState) -> BatchSummary:
    return batch.model_copy(update={"state": state})


def test_an_entry_listed_twice_is_queued_once() -> None:
    started = start_batch(spec("sweep", "/code/one", "/code/one"), (), _facts("/code/one")).batch

    assert started.repos == (progress("/code/one"),)
    assert started.spec.repos == ("/code/one",)


def test_a_symlink_to_an_entry_listed_before_it_is_dropped() -> None:
    facts = {**_facts("/code/one"), "/link": PathFacts(kind="repository", resolved="/code/one")}

    started = start_batch(spec("sweep", "/code/one", "/link"), (), facts).batch

    assert started.repos == (progress("/code/one"),)


def test_a_stopped_batch_holds_its_repositories() -> None:
    stopped = _in_state(summary("paused", progress("/code/one", "stuck")), "stopped")

    started = start_batch(spec("sweep", "/code/one"), (stopped,), _facts("/code/one")).batch

    assert started.repos == (progress("/code/one", "failed", "in batch paused"),)


def test_a_finished_batch_frees_its_repositories() -> None:
    finished = _in_state(summary("old", progress("/code/one", "done")), "finished")

    started = start_batch(spec("sweep", "/code/one"), (finished,), _facts("/code/one")).batch

    assert started.repos == (progress("/code/one"),)


def test_an_entry_two_unfinished_batches_list_names_the_earlier() -> None:
    earlier = summary("first", progress("/code/one"))
    later = _in_state(
        summary("second", progress("/code/one", "failed", "in batch first")), "stopped"
    )

    started = start_batch(spec("sweep", "/code/one"), (earlier, later), _facts("/code/one")).batch

    assert started.repos == (progress("/code/one", "failed", "in batch first"),)


def test_a_batch_whose_only_repository_another_batch_lists_starts_finished() -> None:
    running = summary("first", progress("/code/one"))

    started = start_batch(spec("second", "/code/one"), (running,), _facts("/code/one")).batch

    assert started.state == "finished"
    assert started.repos == (progress("/code/one", "failed", "in batch first"),)


def test_a_batch_with_a_free_repository_beside_a_taken_one_starts_running() -> None:
    running = summary("first", progress("/code/one"))
    facts = _facts("/code/one", "/code/two")

    started = start_batch(spec("second", "/code/one", "/code/two"), (running,), facts).batch

    assert started.state == "running"
    assert started.repos == (
        progress("/code/one", "failed", "in batch first"),
        progress("/code/two"),
    )


def test_a_batch_finished_at_start_frees_its_repositories() -> None:
    running = summary("first", progress("/code/one"))
    facts = _facts("/code/one")
    finished = start_batch(spec("second", "/code/one"), (running,), facts).batch

    started = start_batch(spec("third", "/code/one"), (finished,), facts).batch

    assert started.repos == (progress("/code/one"),)


def test_an_entry_inside_a_repository_an_unfinished_batch_lists_fails() -> None:
    running = summary("first", progress("/code/one"))
    facts = {**_facts("/code/one"), "/code/one/src": PathFacts("repository", "/code/one")}

    started = start_batch(spec("second", "/code/one/src"), (running,), facts).batch

    assert started.repos == (progress("/code/one/src", "failed", "in batch first"),)


def test_a_symlink_to_a_repository_an_unfinished_batch_lists_fails() -> None:
    running = summary("first", progress("/code/one"))
    facts = {**_facts("/code/one"), "/code/link": PathFacts("repository", "/code/one")}

    started = start_batch(spec("second", "/code/link"), (running,), facts).batch

    assert started.repos == (progress("/code/link", "failed", "in batch first"),)


def test_a_clone_with_the_fingerprint_of_one_an_unfinished_batch_lists_fails() -> None:
    running = summary("first", progress("/code/one"))
    fingerprint = f"{'a' * 40} https://example.com/one.git"
    facts = {
        "/code/one": PathFacts("repository", "/code/one", fingerprint),
        "/code/copy": PathFacts("repository", "/code/copy", fingerprint),
    }

    started = start_batch(spec("second", "/code/copy"), (running,), facts).batch

    assert started.repos == (progress("/code/copy", "failed", "in batch first"),)


def test_an_entry_resolving_to_another_repository_is_queued() -> None:
    running = summary("first", progress("/code/one"))
    facts = {**_facts("/code/one"), "/code/link": PathFacts("repository", "/code/two")}

    started = start_batch(spec("second", "/code/link"), (running,), facts).batch

    assert started.repos == (progress("/code/link"),)


def test_a_finished_batch_frees_a_repository_reached_by_another_path() -> None:
    finished = _in_state(summary("old", progress("/code/one", "done")), "finished")
    facts = {"/code/link": PathFacts("repository", "/code/one")}

    started = start_batch(spec("second", "/code/link"), (finished,), facts).batch

    assert started.repos == (progress("/code/link"),)


def test_a_url_an_unfinished_batch_lists_fails_only_by_its_text() -> None:
    url = "https://example.com/one.git"
    running = summary("first", progress(url))

    started = start_batch(spec("second", url, "https://example.com/two.git"), (running,), {}).batch

    assert started.repos == (
        progress(url, "failed", "in batch first"),
        progress("https://example.com/two.git"),
    )


def test_the_held_paths_are_the_path_entries_of_unfinished_batches() -> None:
    running = summary("first", progress("/code/one"), progress("https://example.com/x.git"))
    finished = _in_state(summary("old", progress("/code/two", "done")), "finished")

    assert list_held_paths((running, finished)) == ("/code/one",)
