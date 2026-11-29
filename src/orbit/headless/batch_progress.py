"""What ``orbit batch`` makes of the control plane's events while it greets it and starts, stops,
resumes or deletes a batch, reads the batches or follows one: the catalog it waits for, the
answer to its command, the changes to the batch it follows, and why any failed, without the
control characters the server's text may hold."""

from collections.abc import Callable
from dataclasses import dataclass

from orbit.headless.batch_status import find_batch, word_started, word_unknown_batch, word_updated
from orbit.headless.overview_progress import word_link_failure
from orbit.protocol import (
    BatchesChanged,
    Catalog,
    CommandAccepted,
    CommandRefused,
    Event,
    EventEnvelope,
    LinkState,
)
from orbit.protocol.batches import BatchSpec, BatchSummary
from orbit.wording import strip_controls

HELLO_ID = "batch-hello"
START_ID = "batch-start"
"""The ids ``orbit batch`` sends its ``Hello`` and its command about a batch, such as
``StartBatch``, with."""

CLOSED = "The connection to orbit closed."
"""Why a command failed when the control plane's events ended before it was answered."""

type Item = EventEnvelope | LinkState | None
"""What a command waits on: an event, its link moving, or the end of the events."""


@dataclass(frozen=True)
class Started:
    """The control plane accepted the batch, or the command about it."""


@dataclass(frozen=True)
class Updated:
    """The control plane accepted the batch, updating the one of its name it kept: ``added``
    repositories appended, ``dropped`` ones dropped, and ``kept`` ones kept though the batch no
    longer lists them, as they had started."""

    added: int
    dropped: int
    kept: int


@dataclass(frozen=True)
class Finished:
    """The batch followed finished."""


DETACHED = "Detached; the batch carries on."
"""What ``orbit batch`` says when Ctrl+C stops it following a batch."""


@dataclass(frozen=True)
class Failed:
    """The control plane couldn't be asked, or refused, as ``message`` says."""

    message: str


def pick_item[T](item: Item, pick: Callable[[Event], T | Failed | None]) -> T | Failed | None:
    """What ``pick`` makes of ``item``'s event, or why the link or the events ended; none while
    ``item`` settles nothing."""
    if item is None:
        return Failed(CLOSED)
    return pick(item.payload) if isinstance(item, EventEnvelope) else fail_link(item)


def fail_link(link: LinkState) -> Failed | None:
    """Why the link, now ``link``, failed for good; none while it's up or being retried."""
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


def pick_start(event: Event, name: str) -> Started | BatchSummary | Failed | None:
    """Whether ``event`` accepted the batch ``name``, or why it refused it, as :func:`pick_answer`
    says; or the batch as the ``BatchesChanged`` ``event`` is lists it, told before the answer;
    none for any other event, or a ``BatchesChanged`` that lists no batch ``name``."""
    if isinstance(event, BatchesChanged):
        return find_batch(event.batches, name)
    return pick_answer(event)


def tell_start_outcome(
    before: BatchSummary | None, after: BatchSummary | None, spec: BatchSpec
) -> Started | Updated:
    """What came of starting the batch ``spec``, kept ``before`` as the catalog listed it, if
    it did, and ``after`` as the last change told before it was accepted listed it, if one
    did: started, if it wasn't kept, else updated, counting the entries it gained, those it
    lost, and those it holds that ``spec`` doesn't list."""
    if before is None:
        return Started()
    held = {progress.repo for progress in (after or before).repos}
    had = {progress.repo for progress in before.repos}
    return Updated(
        added=len(held - had), dropped=len(had - held), kept=len(had & held - set(spec.repos))
    )


def word_accepted(spec: BatchSpec, outcome: Started | Updated) -> str:
    """The line saying the batch ``spec`` was started, or updated, as ``outcome`` says."""
    if isinstance(outcome, Updated):
        return word_updated(spec.name, outcome.added, outcome.dropped, outcome.kept)
    return word_started(spec.name, len(spec.repos))


def pick_refusal(event: Event, command_id: str) -> Failed | None:
    """Why ``event`` refused the command sent as ``command_id``, if it did."""
    if isinstance(event, CommandRefused) and event.command_id == command_id:
        return Failed(strip_controls(event.message))
    return None


def pick_change(event: Event, name: str) -> BatchSummary | Failed | None:
    """The batch ``name`` as the ``BatchesChanged`` ``event`` is lists it, or why it can't be
    followed further, as it lists no batch ``name``; none for any other event."""
    if not isinstance(event, BatchesChanged):
        return None
    batch = find_batch(event.batches, name)
    return Failed(word_unknown_batch(name)) if batch is None else batch
