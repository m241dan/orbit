from collections.abc import Callable
from dataclasses import dataclass

from orbit.headless.batch_status import word_started, word_unknown_batch, word_updated
from orbit.headless.overview_progress import word_link_failure
from orbit.protocol import (
    BatchChanged,
    BatchDeleted,
    Catalog,
    CommandAccepted,
    CommandRefused,
    Event,
    EventEnvelope,
    LinkState,
)
from orbit.protocol.batches import BatchSpec, BatchSummary, BatchUpdate
from orbit.wording import strip_controls

HELLO_ID = "batch-hello"
START_ID = "batch-start"

CLOSED = "The connection to orbit closed."

type Item = EventEnvelope | LinkState | None


@dataclass(frozen=True)
class Started:
    pass


@dataclass(frozen=True)
class Finished:
    pass


DETACHED = "Detached; the batch carries on."


@dataclass(frozen=True)
class Failed:
    message: str


def pick_item[T](item: Item, pick: Callable[[Event], T | Failed | None]) -> T | Failed | None:
    if item is None:
        return Failed(CLOSED)
    return pick(item.payload) if isinstance(item, EventEnvelope) else fail_link(item)


def fail_link(link: LinkState) -> Failed | None:
    failure = word_link_failure(link)
    return None if failure is None else Failed(failure)


def pick_catalog(event: Event) -> Catalog | Failed | None:
    if isinstance(event, Catalog):
        return event
    return pick_refusal(event, HELLO_ID)


def pick_answer(event: Event) -> Started | Failed | None:
    if isinstance(event, CommandAccepted) and event.command_id == START_ID:
        return Started()
    return pick_refusal(event, START_ID)


def pick_start_answer(event: Event) -> Started | BatchUpdate | Failed | None:
    if isinstance(event, CommandAccepted) and event.command_id == START_ID:
        return Started() if event.batch_update is None else event.batch_update
    return pick_refusal(event, START_ID)


def pick_start(event: Event, name: str) -> Started | BatchUpdate | BatchSummary | Failed | None:
    if isinstance(event, BatchChanged):
        return event.batch if event.batch.name == name else None
    return pick_start_answer(event)


def word_accepted(spec: BatchSpec, outcome: Started | BatchUpdate) -> str:
    if isinstance(outcome, BatchUpdate):
        return word_updated(spec.name, outcome.added, outcome.dropped, outcome.kept)
    return word_started(spec.name, len(spec.repos))


def pick_refusal(event: Event, command_id: str) -> Failed | None:
    if isinstance(event, CommandRefused) and event.command_id == command_id:
        return Failed(strip_controls(event.message))
    return None


def pick_change(event: Event, name: str) -> BatchSummary | Failed | None:
    match event:
        case BatchChanged(batch=batch) if batch.name == name:
            return batch
        case BatchDeleted() if event.name == name:
            return Failed(word_unknown_batch(name))
        case _:
            return None
