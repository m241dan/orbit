import pytest

from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.domain.batches import list_held_paths, start_batch
from orbit.protocol.batches import BatchState, BatchSummary, RepoProgress
from tests.batch_fakes import progress, spec, summary


def _facts(*paths: str) -> dict[str, PathFacts]:
    return {path: PathFacts(kind="repository", resolved=path) for path in paths}


def _in_state(batch: BatchSummary, state: BatchState) -> BatchSummary:
    return batch.model_copy(update={"state": state})


ONE = "/code/one"
TWO = "/code/two"
URL = "https://example.com/one.git"
OTHER_URL = "https://example.com/two.git"
PRINT = f"{'a' * 40} {URL}"
FACTS = {
    ONE: PathFacts("repository", ONE, PRINT),
    TWO: PathFacts("repository", TWO),
    "/link/one": PathFacts("repository", ONE),
    "/link/two": PathFacts("repository", TWO),
    "/code/copy": PathFacts("repository", "/code/copy", PRINT),
}
RUNNING = summary("first", progress(ONE))
STOPPED = _in_state(summary("paused", progress(ONE, "stuck")), "stopped")
FINISHED = _in_state(summary("old", progress(ONE, "done")), "finished")


def _taken(entry: str, batch: str = "first") -> RepoProgress:
    return progress(entry, "failed", f"in batch {batch}")


@pytest.mark.parametrize(
    ("kept", "entries", "repos"),
    [
        ((), (ONE, ONE), (progress(ONE),)),
        ((), (ONE, "/link/one"), (progress(ONE),)),
        ((STOPPED,), (ONE,), (_taken(ONE, "paused"),)),
        ((FINISHED,), (ONE,), (progress(ONE),)),
        ((FINISHED,), ("/link/one",), (progress("/link/one"),)),
        ((RUNNING, STOPPED), (ONE,), (_taken(ONE),)),
        ((RUNNING,), (ONE, TWO), (_taken(ONE), progress(TWO))),
        ((RUNNING,), ("/link/one",), (_taken("/link/one"),)),
        ((RUNNING,), ("/link/two",), (progress("/link/two"),)),
        ((RUNNING,), ("/code/copy",), (_taken("/code/copy"),)),
        ((summary("first", progress(URL)),), (URL, OTHER_URL), (_taken(URL), progress(OTHER_URL))),
    ],
    ids=[
        "listed twice",
        "symlink to one before it",
        "held by a stopped batch",
        "freed by a finished batch",
        "freed by a finished batch, by another path",
        "in two unfinished batches",
        "free beside one taken",
        "another path to one taken",
        "another path to one free",
        "clone of one taken",
        "urls compared by their text",
    ],
)
def test_an_entry_is_queued_once_or_fails_naming_the_first_unfinished_batch_holding_it(
    kept: tuple[BatchSummary, ...], entries: tuple[str, ...], repos: tuple[RepoProgress, ...]
) -> None:
    started = start_batch(spec("sweep", *entries), kept, FACTS).batch

    assert started.repos == repos
    assert started.spec.repos == tuple(repo.repo for repo in repos)
    settled = all(repo.state == "failed" for repo in repos)
    assert started.state == ("finished" if settled else "running")


def test_a_batch_finished_at_start_frees_its_repositories() -> None:
    running = summary("first", progress("/code/one"))
    facts = _facts("/code/one")
    finished = start_batch(spec("second", "/code/one"), (running,), facts).batch

    started = start_batch(spec("third", "/code/one"), (finished,), facts).batch

    assert started.repos == (progress("/code/one"),)


def test_the_held_paths_are_the_path_entries_of_unfinished_batches() -> None:
    running = summary("first", progress("/code/one"), progress("https://example.com/x.git"))
    finished = _in_state(summary("old", progress("/code/two", "done")), "finished")

    assert list_held_paths((running, finished)) == ("/code/one",)
