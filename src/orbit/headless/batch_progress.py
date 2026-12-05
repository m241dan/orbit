"""The rules for what ``orbit batch`` makes of the control plane's events while it greets it and
starts, stops, resumes or deletes a batch, reads the batches or follows one: the catalog it waits
for, the answer to its command, the changes to the batch it follows, and why any failed, without the
control characters the server's text may hold."""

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
"""The ids ``orbit batch`` sends its ``Hello`` and its command about a batch, such as
``StartBatch``, with."""

CLOSED = "The connection to orbit closed."
"""The reason a command failed when the control plane's events ended before it was answered."""

type Item = EventEnvelope | LinkState | None
"""The things a command waits on: an event, its link moving, or the end of the events."""


@dataclass(frozen=True)
class Started:
    """The control plane accepted the batch, or the command about it."""


@dataclass(frozen=True)
class Finished:
    """The batch followed finished."""


DETACHED = "Detached; the batch carries on."
"""The line ``orbit batch`` says when Ctrl+C stops it following a batch."""


@dataclass(frozen=True)
class Failed:
    """The control plane couldn't be asked, or refused, as ``message`` says."""

    message: str


def pick_item[T](item: Item, pick: Callable[[Event], T | Failed | None]) -> T | Failed | None:
    """The answer ``pick`` makes of ``item``'s event, or why the link or the events ended; none
    while ``item`` settles nothing."""
    if item is None:
        return Failed(CLOSED)
    return pick(item.payload) if isinstance(item, EventEnvelope) else fail_link(item)


def fail_link(link: LinkState) -> Failed | None:
    """The reason the link, now ``link``, failed for good; none while it's up or being retried."""
    failure = word_link_failure(link)
    return None if failure is None else Failed(failure)


def pick_catalog(event: Event) -> Catalog | Failed | None:
    """The catalog ``event`` is, or why ``event`` refused the greeting."""
    if isinstance(event, Catalog):
        return event
    return pick_refusal(event, HELLO_ID)


def pick_answer(event: Event) -> Started | Failed | None:
    """Whether ``event`` accepted the batch, or the command about it, or why it refused it."""
    if isinstance(event, CommandAccepted) and event.command_id == START_ID:
        return Started()
    return pick_refusal(event, START_ID)


def pick_start_answer(event: Event) -> Started | BatchUpdate | Failed | None:
    """Whether ``event`` accepted the batch, started anew, or what updating the one of its name
    did, as the control plane counted it, or why it refused it."""
    if isinstance(event, CommandAccepted) and event.command_id == START_ID:
        return Started() if event.batch_update is None else event.batch_update
    return pick_refusal(event, START_ID)


def pick_start(event: Event, name: str) -> Started | BatchUpdate | BatchSummary | Failed | None:
    """The answer ``event`` gave to starting the batch ``name``, as :func:`pick_start_answer`
    says; or the batch ``name`` as the ``BatchChanged`` ``event`` is keeps it, told before the
    answer; none for any other event, or a ``BatchChanged`` of another batch."""
    if isinstance(event, BatchChanged):
        return event.batch if event.batch.name == name else None
    return pick_start_answer(event)


def word_accepted(spec: BatchSpec, outcome: Started | BatchUpdate) -> str:
    """The line saying the batch ``spec`` was started, or updated, as ``outcome`` says."""
    if isinstance(outcome, BatchUpdate):
        return word_updated(spec.name, outcome.added, outcome.dropped, outcome.kept)
    return word_started(spec.name, len(spec.repos))


def pick_refusal(event: Event, command_id: str) -> Failed | None:
    """The reason ``event`` refused the command sent as ``command_id``, if it did."""
    if isinstance(event, CommandRefused) and event.command_id == command_id:
        return Failed(strip_controls(event.message))
    return None


def pick_change(event: Event, name: str) -> BatchSummary | Failed | None:
    """The batch ``name`` as the ``BatchChanged`` ``event`` is keeps it, or why it can't be
    followed further, as the ``BatchDeleted`` ``event`` is deletes it; none for any other event,
    or one about another batch."""
    match event:
        case BatchChanged(batch=batch) if batch.name == name:
            return batch
        case BatchDeleted() if event.name == name:
            return Failed(word_unknown_batch(name))
        case _:
            return None
