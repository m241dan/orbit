"""Where a batch kept again goes among the batches kept: in place of the batch of its name, or
after them all, as the store keeps them; and what's left once one is deleted."""

from orbit.protocol.batches import drop_batch, put_batch
from tests.batch_fakes import progress, summary


def test_putting_a_new_batch_appends_it() -> None:
    first, second = summary("a", progress("/code/one")), summary("b", progress("/code/two"))

    assert put_batch((first,), second) == (first, second)


def test_putting_a_batch_into_none_kept_keeps_it_alone() -> None:
    batch = summary("a", progress("/code/one"))

    assert put_batch((), batch) == (batch,)


def test_putting_a_batch_with_a_name_kept_replaces_it_in_place() -> None:
    first, second = summary("a", progress("/code/one")), summary("b", progress("/code/two"))
    stopped = first.model_copy(update={"state": "stopped"})

    assert put_batch((first, second), stopped) == (stopped, second)


def test_a_batch_deleted_is_dropped_and_the_others_keep_their_order() -> None:
    kept = tuple(summary(name, progress(f"/code/{name}")) for name in "abc")
    assert drop_batch(kept, "b") == (kept[0], kept[2])
