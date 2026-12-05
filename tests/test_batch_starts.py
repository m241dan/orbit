"""Starting a batch on a control plane: it's checked and kept in the store, told to every
connection and listed in the Catalog, each repository queued but for one another unfinished batch
has, or the batch of its name updated; a local orbit refuses it, as does a spec that breaks the
rules, and a store that can't list them refuses it as internal while greetings go on without
them."""

import asyncio

from orbit.agent import ControlPlane
from orbit.agent.application.batches import Batches
from orbit.agent.application.control_plane import PlaneParts
from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.domain.batches import LOCAL_BATCHES, RESHAPED
from orbit.headless.batch_progress import pick_catalog
from orbit.protocol import (
    INTERNAL,
    INVALID,
    BatchChanged,
    BatchDeleted,
    Catalog,
    CommandAccepted,
    DeleteBatch,
    Event,
    StartBatch,
)
from orbit.protocol.batches import BatchSummary, BatchUpdate, StageSpec
from orbit.tui.view.catalog import CatalogState
from tests.agent_fakes import HELLO
from tests.batch_fakes import STAGES, FakeBatchStore, GatedBatchStore, progress, spec, summary
from tests.connection_helpers import joined, say, taken
from tests.loop_quiet import quiet_within
from tests.plane_fakes import FakeSource, payloads, refused, welcomed, workspace

QUEUED = summary("bug-sweep", progress("/code/one"), progress("/code/two"))
"""The batch :func:`spec` starts, as it's kept."""


def serving(store: FakeBatchStore) -> ControlPlane:
    """A control plane serving the workspace ``a`` from a fake source, keeping batches in
    ``store``."""
    return ControlPlane([workspace("a")], workspaces=FakeSource(), parts=PlaneParts(batches=store))


async def greeted_batches(plane: ControlPlane) -> tuple[BatchSummary, ...]:
    """The batches the Catalog lists that greets a new connection to ``plane``."""
    connection = plane.connect()
    await say(connection, "hello", HELLO)
    catalog = payloads(taken(connection))[-1]
    assert isinstance(catalog, Catalog)
    return catalog.batches


async def test_a_batch_started_is_kept_and_told_to_every_connection() -> None:
    store = FakeBatchStore()
    plane = serving(store)
    attached = await joined(plane, host=plane.hosts[0])
    taken(attached)
    starter = await welcomed(plane)

    await say(starter, "start", StartBatch(spec=spec()))
    told = payloads(taken(starter))
    told_attached = payloads(taken(attached))
    await plane.close()

    changed = BatchChanged(batch=QUEUED)
    assert told == [changed, CommandAccepted(command_id="start")]
    assert told_attached == [changed]
    assert store.kept == {"bug-sweep": QUEUED}


async def test_a_batch_started_beside_one_kept_is_told_alone() -> None:
    kept = summary("nightly", progress("/code/three", "running", stage=1, phase=2))
    plane = serving(FakeBatchStore(kept))
    starter = await welcomed(plane)

    await say(starter, "start", StartBatch(spec=spec()))
    told = payloads(taken(starter))
    await plane.close()

    assert told[0] == BatchChanged(batch=QUEUED)


async def test_a_connection_greeted_later_finds_the_batch_queued_in_its_catalog() -> None:
    plane = serving(FakeBatchStore())
    await say(await welcomed(plane), "start", StartBatch(spec=spec()))

    batches = await greeted_batches(plane)
    await plane.close()

    assert batches == (QUEUED,)
    assert {repo.state for repo in batches[0].repos} == {"queued"}


async def test_the_catalog_lists_the_batches_the_store_kept_before_reading_them_once() -> None:
    kept = summary("nightly", progress("/code/three", "running", stage=1, phase=2))
    store = FakeBatchStore(kept)
    plane = serving(store)

    first, second = await greeted_batches(plane), await greeted_batches(plane)
    await plane.close()

    assert first == second == (kept,)
    assert store.listed == 1


async def test_a_local_orbit_refuses_batches() -> None:
    plane = ControlPlane([workspace("a")], parts=PlaneParts(batches=FakeBatchStore()))
    connection = await welcomed(plane)

    await say(connection, "start", StartBatch(spec=spec()))
    outcome = payloads(taken(connection))
    batches = await greeted_batches(plane)
    await plane.close()

    assert outcome == [refused("start", INVALID, LOCAL_BATCHES)]
    assert batches == ()


async def test_a_stage_without_done_is_refused_as_invalid_naming_it() -> None:
    store = FakeBatchStore()
    plane = serving(store)
    connection = await welcomed(plane)
    undone = StageSpec(title="Ship it", goal="Release the fix.")
    broken = spec().model_copy(update={"stages": (*STAGES, undone)})

    await say(connection, "start", StartBatch(spec=broken))
    outcome = payloads(taken(connection))
    await plane.close()

    message = "Stage Ship it has no done; say when its goal is met."
    assert outcome == [refused("start", INVALID, message)]
    assert store.kept == {}


async def test_a_name_kept_already_updates_that_batch_and_tells_it() -> None:
    store = FakeBatchStore(QUEUED)
    plane = serving(store)
    connection = await welcomed(plane)

    await say(connection, "start", StartBatch(spec=spec("bug-sweep", "/code/one", "/code/three")))
    outcome = payloads(taken(connection))
    await plane.close()

    updated = summary("bug-sweep", progress("/code/one"), progress("/code/three"))
    counts = BatchUpdate(added=1, dropped=1, kept=0)
    accepted = CommandAccepted(command_id="start", batch_update=counts)
    assert outcome == [BatchChanged(batch=updated), accepted]
    assert store.kept == {"bug-sweep": updated}


async def test_an_update_removing_a_passed_stage_is_refused_as_invalid() -> None:
    passed = summary("bug-sweep", progress("/code/one", "running", stage=1))
    store = FakeBatchStore(passed)
    plane = serving(store)
    connection = await welcomed(plane)
    shortened = spec("bug-sweep", "/code/one").model_copy(update={"stages": STAGES[1:]})

    await say(connection, "start", StartBatch(spec=shortened))
    outcome = payloads(taken(connection))
    await plane.close()

    assert outcome == [refused("start", INVALID, RESHAPED)]
    assert store.kept == {"bug-sweep": passed}


async def test_a_repository_in_an_unfinished_batch_fails_in_the_second() -> None:
    finished = summary("old", progress("/code/two", "done")).model_copy(
        update={"state": "finished"}
    )
    store = FakeBatchStore(summary("bug-sweep", progress("/code/one")), finished)
    plane = serving(store)
    connection = await welcomed(plane)

    await say(connection, "start", StartBatch(spec=spec("second", "/code/one", "/code/two")))
    await plane.close()

    assert store.kept["second"].repos == (
        progress("/code/one", "failed", "in batch bug-sweep"),
        progress("/code/two"),
    )


async def test_an_entry_listed_twice_is_queued_once() -> None:
    store = FakeBatchStore()
    plane = serving(store)
    connection = await welcomed(plane)

    await say(connection, "start", StartBatch(spec=spec("twice", "/code/one", "/code/one")))
    await plane.close()

    assert store.kept["twice"].repos == (progress("/code/one"),)


async def test_a_second_start_of_a_name_being_saved_updates_it_once_kept() -> None:
    store = GatedBatchStore()
    plane = serving(store)
    first, second = await welcomed(plane), await welcomed(plane)

    starting = asyncio.ensure_future(say(first, "first", StartBatch(spec=spec())))
    await asyncio.wait_for(store.saving.wait(), 5)
    racing = asyncio.ensure_future(
        say(second, "second", StartBatch(spec=spec("bug-sweep", "/code/one")))
    )
    await quiet_within(0.5)
    store.gate.set()
    await asyncio.wait_for(asyncio.gather(starting, racing), 5)
    outcome = payloads(taken(second))
    batches = await greeted_batches(plane)
    await plane.close()

    counts = BatchUpdate(added=0, dropped=1, kept=0)
    assert outcome[-1] == CommandAccepted(command_id="second", batch_update=counts)
    assert store.saves == 2
    assert batches == (summary("bug-sweep", progress("/code/one")),)


async def test_a_batch_the_store_cant_keep_is_refused_as_internal_and_told_to_no_one() -> None:
    store = FakeBatchStore()
    store.save_fails = "disk full"
    plane = serving(store)
    connection = await welcomed(plane)

    await say(connection, "start", StartBatch(spec=spec()))
    outcome = payloads(taken(connection))
    batches = await greeted_batches(plane)
    await plane.close()

    assert [(event.type, getattr(event, "code", None)) for event in outcome] == [
        ("command_refused", INTERNAL)
    ]
    assert batches == ()


async def test_a_store_that_cant_list_refuses_a_start_as_internal_and_is_read_again() -> None:
    store = FakeBatchStore(QUEUED, list_fails=True)
    plane = serving(store)
    connection = await welcomed(plane)

    await say(connection, "start", StartBatch(spec=spec("second", "/code/three")))
    outcome = payloads(taken(connection))
    store.list_fails = False
    batches = await greeted_batches(plane)
    await plane.close()

    assert [(event.type, getattr(event, "code", None)) for event in outcome] == [
        ("command_refused", INTERNAL)
    ]
    assert batches == (QUEUED,)
    assert store.kept == {"bug-sweep": QUEUED}


async def test_a_greeting_lists_no_batches_while_the_store_cant_list_them() -> None:
    plane = serving(FakeBatchStore(QUEUED, list_fails=True))

    batches = await greeted_batches(plane)
    await plane.close()

    assert batches == ()


async def test_a_change_after_a_greeting_without_batches_brings_every_batch_kept_in_order() -> None:
    kept = summary("nightly", progress("/code/three", "running", stage=1, phase=2))
    store = FakeBatchStore(kept, list_fails=True)
    plane = serving(store)
    connection = plane.connect()
    await say(connection, "hello", HELLO)
    store.list_fails = False

    await say(connection, "start", StartBatch(spec=spec()))
    told = payloads(taken(connection))
    await plane.close()

    state = CatalogState()
    for event in told:
        if isinstance(event, Catalog):
            state.follow(event)
        elif isinstance(event, BatchChanged | BatchDeleted):
            state.follow_batches(event)
    listed = [pick_catalog(event) for event in told if isinstance(event, Catalog)]
    assert state.batches == (kept, QUEUED)
    assert isinstance(listed[-1], Catalog)
    assert listed[-1].batches == (kept, QUEUED)
    assert told[-1] == CommandAccepted(command_id="start")


async def test_a_change_after_a_greeting_with_its_batches_is_told_alone() -> None:
    plane = serving(FakeBatchStore(summary("nightly", progress("/code/three"))))
    connection = await welcomed(plane)

    await say(connection, "start", StartBatch(spec=spec()))
    await say(connection, "again", StartBatch(spec=spec("second", "/code/four")))
    told = payloads(taken(connection))
    await plane.close()

    assert not any(isinstance(event, Catalog) for event in told)


def types(told: list[Event]) -> list[str]:
    """The type of each event ``told``, in order."""
    return [event.type for event in told]


async def test_only_the_first_change_after_a_greeting_without_batches_brings_a_catalog() -> None:
    store = FakeBatchStore(list_fails=True)
    plane = serving(store)
    connection = await welcomed(plane)
    store.list_fails = False

    await say(connection, "start", StartBatch(spec=spec()))
    await say(connection, "again", StartBatch(spec=spec("second", "/code/four")))
    told = payloads(taken(connection))
    await plane.close()

    assert types(told) == [
        "batch_changed",
        "catalog",
        "command_accepted",
        "batch_changed",
        "command_accepted",
    ]


async def test_a_deletion_after_a_greeting_without_batches_brings_a_catalog_without_it() -> None:
    nightly = summary("nightly", progress("/code/three"))
    old = summary("old", progress("/code/two", "done")).model_copy(update={"state": "finished"})
    store = FakeBatchStore(nightly, old, list_fails=True)
    plane = serving(store)
    connection = await welcomed(plane)
    store.list_fails = False

    await say(connection, "delete", DeleteBatch(name="old"))
    told = payloads(taken(connection))
    await plane.close()

    assert types(told) == ["batch_deleted", "catalog", "command_accepted"]
    catalog = told[1]
    assert isinstance(catalog, Catalog)
    assert catalog.batches == (nightly,)


async def test_a_finishing_change_after_a_greeting_without_batches_lists_before_finishing() -> None:
    store = FakeBatchStore(summary("nightly", progress("/code/three")), list_fails=True)
    plane = serving(store)
    connection = await welcomed(plane)
    store.list_fails = False

    await say(connection, "start", StartBatch(spec=spec("second", "/code/three")))
    told = payloads(taken(connection))
    await plane.close()

    assert types(told) == ["batch_changed", "catalog", "batch_finished", "command_accepted"]


async def test_a_catalog_whose_own_read_fails_is_owed_again_to_the_next_change() -> None:
    store = FakeBatchStore(QUEUED, list_fails=True)
    plane = serving(store)
    connection = await welcomed(plane)

    # No change reaches the plane while the store can't list, as each reads the batches first.
    await plane._tell_batches(BatchChanged(batch=QUEUED))
    unread = payloads(taken(connection))
    store.list_fails = False
    await say(connection, "start", StartBatch(spec=spec("second", "/code/four")))
    told = payloads(taken(connection))
    await plane.close()

    second = summary("second", progress("/code/four"))
    assert types(unread) == ["batch_changed", "catalog"]
    assert types(told) == ["batch_changed", "catalog", "command_accepted"]
    catalog = told[1]
    assert isinstance(catalog, Catalog)
    assert catalog.batches == (QUEUED, second)


async def test_updating_a_batch_not_kept_or_leaving_it_unchanged_keeps_and_tells_nothing() -> None:
    store = FakeBatchStore(QUEUED)
    told: list[Event] = []

    async def tell(event: Event) -> None:
        told.append(event)

    batches = Batches(store, FakeSource(), None, tell)

    await batches.update("nightly", lambda batch: batch.model_copy(update={"state": "stopped"}))
    await batches.update("bug-sweep", lambda batch: batch)

    assert told == []
    assert store.kept == {"bug-sweep": QUEUED}


async def test_a_path_inside_a_repository_an_unfinished_batch_lists_fails_in_the_second() -> None:
    store = FakeBatchStore(summary("bug-sweep", progress("/code/one")))
    source = FakeSource()
    source.facts["/code/one/src"] = PathFacts(kind="repository", resolved="/code/one")
    plane = ControlPlane([workspace("a")], workspaces=source, parts=PlaneParts(batches=store))
    connection = await welcomed(plane)

    await say(connection, "start", StartBatch(spec=spec("second", "/code/one/src")))
    await plane.close()

    assert store.kept["second"].repos == (
        progress("/code/one/src", "failed", "in batch bug-sweep"),
    )
