"""When keeping a batch tells that it finished: once it becomes ``finished``, counting its
repositories ``done``, ``stuck`` and ``failed``, and not while it's finished already."""

from orbit.agent.domain.batches import find_finish
from orbit.protocol import BatchFinished
from orbit.protocol.batches import BatchState, BatchSummary
from tests.batch_fakes import progress, summary


def batch(state: BatchState) -> BatchSummary:
    """The batch ``bug-sweep`` in ``state``, with a repository done, two stuck and one failed."""
    repos = (
        progress("/code/one", "done"),
        progress("/code/two", "stuck"),
        progress("/code/three", "stuck"),
        progress("/code/four", "failed"),
    )
    return summary("bug-sweep", *repos).model_copy(update={"state": state})


def test_a_running_batch_becoming_finished_tells_its_counts() -> None:
    assert find_finish((batch("running"),), batch("finished")) == BatchFinished(
        name="bug-sweep", done=1, stuck=2, failed=1
    )


def test_a_stopped_batch_becoming_finished_tells_it() -> None:
    assert find_finish((batch("stopped"),), batch("finished")) is not None


def test_a_new_batch_finished_at_once_tells_it() -> None:
    other = summary("nightly", progress("/code/five", "done")).model_copy(
        update={"state": "finished"}
    )

    assert find_finish((other,), batch("finished")) is not None


def test_a_batch_finished_already_tells_nothing() -> None:
    assert find_finish((batch("finished"),), batch("finished")) is None


def test_a_batch_not_finished_tells_nothing() -> None:
    assert find_finish((batch("finished"),), batch("running")) is None
    assert find_finish((), batch("stopped")) is None
