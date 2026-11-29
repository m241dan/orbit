"""Stopping, resuming and deleting a batch from the batch view, without the screen showing it: the
keys that apply in each state, the confirmations asked, and a refusal shown under the list."""

import pytest

from orbit.protocol import DeleteBatch, ResumeBatch, StopBatch
from orbit.protocol.batches import BatchState
from orbit.tui.view.batches import (
    DELETE_TITLE,
    STOP_NOW_TITLE,
    BatchAction,
    BatchList,
    can_act,
    word_delete,
    word_stop_now,
)
from tests.batch_view_fakes import BatchView, batch, progress

REPOS = (
    progress("/src/one", "running", "W1"),
    progress("/src/two", "running", "W2"),
    progress("/src/three", "queued"),
)


def opened(state: BatchState = "running") -> tuple[BatchView, BatchList]:
    """The batch view of a batch ``state``, and its fake screen."""
    view = BatchView()
    return view, BatchList(view, "bug-sweep", (batch(REPOS, state=state),), ())


def sent(view: BatchView) -> list[object]:
    return [command for command, _ in view.sent]


@pytest.mark.parametrize(
    ("act", "states"),
    [
        ("stop", {"running"}),
        ("stop_now", {"running", "stopped"}),
        ("resume", {"stopped", "finished"}),
        ("delete", {"running", "stopped", "finished"}),
    ],
)
def test_each_action_applies_to_its_states(act: BatchAction, states: set[BatchState]) -> None:
    every: tuple[BatchState, ...] = ("running", "stopped", "finished")
    assert {state for state in every if can_act(act, state)} == states


def test_stopping_now_asks_about_the_repositories_running() -> None:
    assert word_stop_now(batch(REPOS)) == "Cancel the running work in 2 repositories?"
    assert word_stop_now(batch(REPOS[:1])) == "Cancel the running work in 1 repository?"


def test_deleting_asks_naming_the_batch_as_plain_text() -> None:
    assert word_delete("[b]sweep\x1b") == "Delete batch [b]sweep? Its sessions are kept."


async def test_stop_sends_stop_batch_letting_the_phases_finish() -> None:
    view, shown = opened()
    await shown.stop()
    assert sent(view) == [StopBatch(name="bug-sweep", mode="finish")]


async def test_stop_on_a_stopped_batch_sends_nothing() -> None:
    view, shown = opened("stopped")
    await shown.stop()
    assert sent(view) == []


async def test_stop_now_confirmed_sends_stop_batch_now() -> None:
    view, shown = opened()
    shown.stop_now()
    [(title, message, _, then)] = view.confirms
    assert (title, message) == (STOP_NOW_TITLE, "Cancel the running work in 2 repositories?")
    await then()
    assert sent(view) == [StopBatch(name="bug-sweep", mode="now")]


def test_stop_now_not_confirmed_sends_nothing() -> None:
    view, shown = opened()
    shown.stop_now()
    assert len(view.confirms) == 1
    assert sent(view) == []


def test_stop_now_on_a_finished_batch_asks_nothing() -> None:
    view, shown = opened("finished")
    shown.stop_now()
    assert view.confirms == []


async def test_resume_sends_resume_batch_for_a_stopped_batch() -> None:
    view, shown = opened("stopped")
    await shown.resume()
    assert sent(view) == [ResumeBatch(name="bug-sweep")]


async def test_resume_on_a_running_batch_does_nothing() -> None:
    view, shown = opened()
    await shown.resume()
    assert sent(view) == []


async def test_delete_confirmed_sends_delete_batch_and_shows_a_refusal() -> None:
    view, shown = opened()
    shown.delete()
    [(title, message, _, then)] = view.confirms
    assert (title, message) == (DELETE_TITLE, "Delete batch bug-sweep? Its sessions are kept.")
    await then()
    [(command, awaited)] = view.sent
    assert command == DeleteBatch(name="bug-sweep")
    assert awaited.why is not None
    awaited.why("Stop the batch first.")
    assert view.note == "Stop the batch first."


async def test_a_change_sent_clears_the_refusal_shown() -> None:
    view, shown = opened("stopped")
    view.note = "Stop the batch first."
    await shown.resume()
    assert view.note is None


async def test_a_refusal_after_the_view_closed_shows_nothing() -> None:
    view, shown = opened("stopped")
    await shown.resume()
    [(_, awaited)] = view.sent
    view.is_attached = False
    assert awaited.why is not None
    awaited.why("No batch named bug-sweep.")
    assert view.note is None


async def test_nothing_applies_once_the_batch_is_gone() -> None:
    view, shown = opened("stopped")
    shown.show((), ())
    await shown.resume()
    shown.stop_now()
    shown.delete()
    assert sent(view) == []
    assert view.confirms == []
