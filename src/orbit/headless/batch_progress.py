from dataclasses import dataclass

from orbit.headless.batch_status import word_started, word_unknown_batch, word_updated
from orbit.headless.exchange_progress import Failed, pick_answer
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
    return pick_answer(event, CHANGE_ID, lambda _: Changed())


def pick_start_answer(event: Event) -> Started | BatchUpdate | Failed | None:
    return pick_answer(event, START_ID, read_start_answer)


def read_start_answer(accepted: CommandAccepted) -> Started | BatchUpdate:
    return Started() if accepted.batch_update is None else accepted.batch_update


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
