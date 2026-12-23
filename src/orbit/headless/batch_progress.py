from dataclasses import dataclass

from orbit.headless.batch_status import word_started, word_unknown_batch, word_updated
from orbit.headless.exchange_progress import Failed, pick_refusal
from orbit.protocol import BatchChanged, BatchDeleted, CommandAccepted, Event
from orbit.protocol.batches import BatchSpec, BatchSummary, BatchUpdate

HELLO_ID = "batch-hello"
START_ID = "batch-start"
CHANGE_ID = "batch-change"


@dataclass(frozen=True)
class Started:
    pass


@dataclass(frozen=True)
class Changed:
    pass


@dataclass(frozen=True)
class Finished:
    pass


DETACHED = "Detached; the batch carries on."


def pick_change_answer(event: Event) -> Changed | Failed | None:
    if isinstance(event, CommandAccepted) and event.command_id == CHANGE_ID:
        return Changed()
    return pick_refusal(event, CHANGE_ID)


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


def pick_change(event: Event, name: str) -> BatchSummary | Failed | None:
    match event:
        case BatchChanged(batch=batch) if batch.name == name:
            return batch
        case BatchDeleted() if event.name == name:
            return Failed(word_unknown_batch(name))
        case _:
            return None
